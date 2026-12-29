from datetime import timedelta
from unittest.mock import patch
import hashlib
import base64
from urllib.parse import urlsplit, parse_qs, unquote

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import MFAProfile, IntegrationToken, AuditEvent, Equipment
from .nexo_mfa import hotp, cipher, ENROLL, recovery_digest, VERIFIED, enrollment_qr


@override_settings(SECURE_SSL_REDIRECT=False, REQUIRE_ADMIN_MFA=False)
class MFATests(TestCase):
    def setUp(self):
        self.password = 'Example-password-837!'
        self.user = get_user_model().objects.create_user('tech', password=self.password)
        self.secret = b'12345678901234567890'

    def test_rfc6238_sha1_vectors(self):
        for timestamp, expected in [(59, '94287082'), (1111111109, '07081804'), (1111111111, '14050471'), (1234567890, '89005924'), (2000000000, '69279037'), (20000000000, '65353130')]:
            self.assertEqual(hotp(self.secret, timestamp//30, 8), expected)

    def seed(self):
        self.recovery = 'A' * 32
        return MFAProfile.objects.create(user=self.user, encrypted_secret=cipher().encrypt(self.secret).decode(),
            recovery_hashes=[recovery_digest(self.recovery)], version='version-one')

    def login_password(self, client=None):
        client = client or self.client
        return client.post(reverse('login'), {'username': self.user.username, 'password': self.password})

    @patch('panel.nexo_mfa.step', return_value=1000)
    def test_password_only_never_authenticates_and_code_cannot_replay(self, _):
        profile = self.seed()
        self.assertRedirects(self.login_password(), reverse('mfa_challenge'))
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 302)
        self.assertContains(self.client.post(reverse('mfa_challenge'), {'code': 'not a code'}), 'Código inválido')
        self.assertRedirects(self.client.post(reverse('mfa_challenge'), {'code': hotp(self.secret, 1000)}), reverse('dashboard'))
        profile.refresh_from_db()
        self.assertEqual(profile.last_counter, 1000)
        self.client.post(reverse('logout'))
        self.login_password()
        self.assertContains(self.client.post(reverse('mfa_challenge'), {'code': hotp(self.secret, 1000)}), 'Código inválido')
        self.assertRedirects(self.client.post(reverse('mfa_challenge'), {'code': self.recovery}), reverse('dashboard'))
        profile.refresh_from_db()
        self.assertEqual(profile.recovery_hashes, [])
        self.client.post(reverse('logout'))
        self.login_password()
        self.assertContains(self.client.post(reverse('mfa_challenge'), {'code': self.recovery}), 'Código inválido')

    @patch('panel.nexo_mfa.step', return_value=1000)
    def test_enrollment_requires_password_and_invalidates_old_session(self, _):
        self.client.force_login(self.user)
        before = Client()
        before.force_login(self.user)
        url = reverse('mfa_settings')
        self.assertContains(self.client.get(url), 'Configurar autenticador')
        secret = cipher().decrypt(self.client.session[ENROLL]['secret'].encode())
        data = {'password': 'wrong', 'code': hotp(secret, 1000)}
        self.assertContains(self.client.post(url, data), 'Senha ou código inválido')
        self.assertFalse(MFAProfile.objects.exists())
        data['password'] = self.password
        response = self.client.post(url, data)
        self.assertContains(response, 'MFA ativado')
        codes = response.context['codes']
        self.assertEqual(len(codes), 8)
        profile = MFAProfile.objects.get(user=self.user)
        self.assertNotIn(codes[0], profile.recovery_hashes)
        self.assertEqual(self.client.session[VERIFIED], profile.version)
        self.assertRedirects(before.get(reverse('dashboard')), reverse('login'))
        call_command('reset_mfa', self.user.username, confirm=True)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse('login')))
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertTrue(AuditEvent.objects.filter(action='MFA redefinido pelo administrador do host').exists())

    def test_pending_expiry_and_throttle(self):
        self.seed()
        self.login_password()
        for _ in range(8):
            self.client.post(reverse('mfa_challenge'), {'code': 'bad'})
        self.assertContains(self.client.post(reverse('mfa_challenge'), {'code': self.recovery}), 'Muitas tentativas')
        self.assertNotIn('_auth_user_id', self.client.session)
        data = self.client.session
        data['nexoit_pending_mfa'] = {**data['nexoit_pending_mfa'], 'deadline': 0}
        data.save()
        self.assertRedirects(self.client.get(reverse('mfa_challenge')), reverse('login'))

    @patch('panel.nexo_mfa.step', return_value=1000)
    def test_cancel_challenge_revokes_pending_session(self, _):
        self.seed()
        self.login_password()
        self.assertContains(self.client.get(reverse('mfa_challenge')), 'Voltar ao login')
        self.assertIn('nexoit_pending_mfa', self.client.session)
        self.assertRedirects(self.client.post(reverse('mfa_challenge'), {'action': 'cancel'}), reverse('login'))
        self.assertNotIn('nexoit_pending_mfa', self.client.session)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertRedirects(self.client.post(reverse('mfa_challenge'), {'code': hotp(self.secret, 1000)}), reverse('login'))
        self.assertRedirects(self.login_password(), reverse('mfa_challenge'))

    @override_settings(REQUIRE_ADMIN_MFA=True)
    def test_admin_must_enroll(self):
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('mfa_settings'))
        response = self.client.get(reverse('mfa_settings'))
        self.assertContains(response, 'class="mfa-background" inert')
        self.assertContains(response, 'aria-modal="true"')
        self.assertContains(response, 'data:image/png;base64,')
        self.assertNotContains(response, 'Voltar ao painel')
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertTrue(base64.b64decode(response.context['qr_png']).startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('mfa_settings'))

    def test_qr_payload_matches_pending_secret_without_cached_renderer(self):
        self.client.force_login(self.user)
        with patch('panel.nexo_mfa.render_sensitive_png', return_value=b'fake-png') as encoder:
            response = self.client.get(reverse('mfa_settings'))
        uri = urlsplit(encoder.call_args.args[0])
        self.assertEqual((uri.scheme, uri.netloc, unquote(uri.path)), ('otpauth', 'totp', '/NexoIT:tech'))
        params = parse_qs(uri.query)
        secret = cipher().decrypt(self.client.session[ENROLL]['secret'].encode())
        self.assertEqual(params['secret'], [base64.b32encode(secret).decode()])
        self.assertEqual(params['issuer'], ['NexoIT'])
        self.assertEqual(params['digits'], ['6'])
        self.assertEqual(params['period'], ['30'])
        self.assertEqual(response.context['qr_png'], base64.b64encode(b'fake-png').decode())

    def test_qr_unavailable_preserves_manual_option(self):
        self.client.force_login(self.user)
        with patch('panel.nexo_mfa.render_sensitive_png', side_effect=RuntimeError):
            response = self.client.get(reverse('mfa_settings'))
        self.assertContains(response, 'QR Code indisponível')
        self.assertContains(response, response.context['secret'])


@override_settings(SECURE_SSL_REDIRECT=False, REQUIRE_ADMIN_MFA=False)
class APITests(TestCase):
    def setUp(self):
        self.token = 'A' * 43
        self.model = IntegrationToken.objects.create(name='Read', digest=hashlib.sha256(self.token.encode()).hexdigest(),
            scopes=['read:assets'], expires_at=timezone.now()+timedelta(days=1))
        Equipment.objects.create(state='stock', kind='other', description='Sample')
        self.auth = {'HTTP_AUTHORIZATION': 'Bearer ' + self.token}

    def test_scope_expiration_pagination_and_tls_only(self):
        url = reverse('api_assets')
        self.assertEqual(self.client.get(url, **self.auth).status_code, 400)
        self.assertEqual(self.client.get(url, secure=True).status_code, 401)
        self.assertEqual(self.client.get(reverse('api_summary'), secure=True, **self.auth).status_code, 403)
        self.assertEqual(self.client.get(url, {'limit': 200}, secure=True, **self.auth).status_code, 400)
        payload = self.client.get(url, secure=True, **self.auth).json()
        self.assertEqual(len(payload['items']), 1)
        self.assertNotIn('person', payload['items'][0])
        self.model.expires_at = timezone.now()-timedelta(seconds=1)
        self.model.save()
        self.assertEqual(self.client.get(url, secure=True, **self.auth).status_code, 401)

    def test_admin_ui_issues_once_rotates_and_revokes(self):
        user = get_user_model().objects.create_user('operator')
        admin = get_user_model().objects.create_superuser('admin')
        url = reverse('integration_new')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse('integrations')), 'API REST v1')
        response = self.client.post(url, {'name': 'Dashboard', 'scopes': ['read:summary'], 'days': 30})
        self.assertEqual(response.status_code, 200)
        raw = response.context['token']
        entry = IntegrationToken.objects.get(name='Dashboard')
        self.assertEqual(entry.digest, hashlib.sha256(raw.encode()).hexdigest())
        self.assertNotContains(self.client.get(reverse('integrations')), raw)
        rotate = reverse('integration_rotate', args=[entry.pk])
        new = self.client.post(rotate, {'scopes': ['read:assets'], 'days': 15}).context['token']
        self.assertNotEqual(raw, new)
        revoke = reverse('integration_revoke', args=[entry.pk])
        self.assertEqual(self.client.get(revoke).status_code, 405)
        self.assertRedirects(self.client.post(revoke), reverse('integrations'))
        entry.refresh_from_db()
        self.assertFalse(entry.active)


class LocalBootstrapTests(TestCase):
    @override_settings(LOCAL_TEST_MODE=False)
    def test_bootstrap_refuses_nonlocal_mode(self):
        with self.assertRaises(CommandError):
            call_command('bootstrap_local_admin')
        self.assertFalse(get_user_model().objects.exists())

    @override_settings(LOCAL_TEST_MODE=True)
    def test_bootstrap_only_creates_admin_once_and_ignores_external_config(self):
        from .inventory_sharepoint import configured, flow, SheetError
        with patch.dict('os.environ', {'INVENTORY_FLOW_URL': 'https://example.invalid'}):
            self.assertFalse(configured())
            with self.assertRaises(SheetError):
                flow('read')
        password = 'Local-test-password-4321!'
        with patch('panel.management.commands.bootstrap_local_admin.getpass', side_effect=[password, password]) as prompt:
            call_command('bootstrap_local_admin')
            call_command('bootstrap_local_admin')
        self.assertEqual(prompt.call_count, 2)
        user = get_user_model().objects.get(username='admin')
        self.assertTrue(user.is_superuser and user.check_password(password))

    @override_settings(LOCAL_TEST_MODE=True, REQUIRE_ADMIN_MFA=False, SECURE_SSL_REDIRECT=False)
    def test_first_browser_setup_local_only_once_with_csrf(self):
        url = reverse('local_setup')
        client = Client(enforce_csrf_checks=True)
        self.assertRedirects(client.get(reverse('login')), url)
        self.assertEqual(Client(REMOTE_ADDR='192.0.2.10').get(url).status_code, 404)
        password = 'First-test-password-8927!'
        from .password_policy import INSTALL_PASSWORD
        data = {'setup_password': INSTALL_PASSWORD, 'password': password, 'confirm': password}
        self.assertEqual(client.post(url, data).status_code, 403)
        self.assertEqual(client.get(url).status_code, 200)
        token = client.cookies['nexoit_csrf'].value
        self.assertEqual(client.post(url, {**data, 'setup_password':'incorrect'}, HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertFalse(get_user_model().objects.exists())
        self.assertEqual(client.post(url, {**data, 'password': INSTALL_PASSWORD, 'confirm': INSTALL_PASSWORD}, HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertFalse(get_user_model().objects.exists())
        self.assertRedirects(client.post(url, data, HTTP_X_CSRFTOKEN=token), reverse('dashboard'))
        user = get_user_model().objects.get(username='admin')
        self.assertTrue(user.is_superuser and user.check_password(password))
        self.assertEqual(client.get(url).status_code, 404)
