from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import AuditEvent, LoginAttempt
from .views import login_key


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class LoginBlocksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user('admin', is_superuser=True)
        cls.technician = get_user_model().objects.create_user('technician', password='Correct-password-834!')

    def test_admin_lists_and_releases_both_login_limits_independently(self):
        source_ip = '192.0.2.4'
        login_client = Client(REMOTE_ADDR=source_ip)
        login_url = reverse('login')
        for _ in range(8):
            login_client.post(login_url, {'username': 'technician', 'password': 'wrong'})
        for index in range(22):
            login_client.post(login_url, {'username': f'absent-{index}', 'password': 'wrong'})
        credentials = {'username': 'technician', 'password': 'Correct-password-834!'}
        self.assertContains(login_client.post(login_url, credentials), 'Muitas tentativas')

        user_block = LoginAttempt.objects.get(key=login_key('user', 'technician'))
        ip_block = LoginAttempt.objects.get(key=login_key('ip', source_ip))
        admin_client = Client(enforce_csrf_checks=True)
        admin_client.force_login(self.admin)
        listing = admin_client.get(reverse('login_blocks'))
        self.assertContains(listing, 'technician')
        self.assertContains(listing, source_ip)
        self.assertContains(listing, f'value="{user_block.window_start.isoformat()}"')
        self.assertNotContains(listing, user_block.key)
        self.assertNotContains(listing, 'absent-0')
        headers = {'HTTP_X_CSRFTOKEN': admin_client.cookies['nexoit_csrf'].value}

        for block in (user_block, ip_block):
            url = reverse('login_unblock', args=[block.pk])
            version = {'window_start': block.window_start.isoformat()}
            self.assertEqual(admin_client.get(url).status_code, 405)
            self.assertEqual(admin_client.post(url, version).status_code, 403)
            self.assertEqual(admin_client.post(url, {'window_start': 'stale'}, **headers).status_code, 302)
            self.assertTrue(LoginAttempt.objects.filter(pk=block.pk).exists())
            self.assertRedirects(admin_client.post(url, version, **headers), reverse('login_blocks'))
            self.assertFalse(LoginAttempt.objects.filter(pk=block.pk).exists())
            if block == user_block:
                self.assertContains(login_client.post(login_url, credentials), 'Muitas tentativas')
        self.assertEqual(AuditEvent.objects.filter(actor=self.admin, action='Bloqueio de login removido').count(), 2)
        self.assertRedirects(login_client.post(login_url, credentials), reverse('dashboard'))
        self.assertContains(admin_client.get(reverse('login_blocks')), 'Nenhum bloqueio ativo')

    def test_role_boundary_and_legacy_or_expired_counters(self):
        now = timezone.now()
        legacy_user = LoginAttempt.objects.create(key=login_key('user', 'technician'), failures=8)
        legacy_ip = LoginAttempt.objects.create(key=login_key('ip', '192.0.2.8'), failures=30)
        partial_ip = LoginAttempt.objects.create(key=login_key('ip', '192.0.2.9'), failures=29)
        expired = LoginAttempt.objects.create(
            key=login_key('ip', '192.0.2.10'), kind='ip', ip_address='192.0.2.10',
            failures=30, window_start=now - timedelta(minutes=15),
        )
        listing = reverse('login_blocks')
        unblock = reverse('login_unblock', args=[legacy_user.pk])
        version = {'window_start': legacy_user.window_start.isoformat()}
        self.assertEqual(self.client.get(listing).status_code, 302)
        self.assertEqual(self.client.post(unblock, version).status_code, 302)
        self.client.force_login(self.technician)
        self.assertNotContains(self.client.get(reverse('dashboard')), listing)
        self.assertEqual(self.client.get(listing).status_code, 403)
        self.assertEqual(self.client.post(unblock, version).status_code, 403)
        self.assertTrue(LoginAttempt.objects.filter(pk=legacy_user.pk).exists())
        self.assertFalse(AuditEvent.objects.exists())

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('dashboard')), listing)
        response = self.client.get(listing)
        self.assertContains(response, 'technician')
        self.assertContains(response, 'IP não identificado')
        self.assertEqual({block.pk for block in response.context['page']}, {legacy_user.pk, legacy_ip.pk})
        for block in (partial_ip, expired):
            self.client.post(reverse('login_unblock', args=[block.pk]), {'window_start': block.window_start.isoformat()})
            self.assertTrue(LoginAttempt.objects.filter(pk=block.pk).exists())
        self.assertFalse(AuditEvent.objects.exists())
