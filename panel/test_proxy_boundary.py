"""Security regression: untrusted forwarding headers and independent client limits."""
from unittest.mock import patch
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model
from .models import LoginAttempt
from .views import login_key


@override_settings(LOCAL_TEST_MODE=False, REQUIRE_ADMIN_MFA=False, SECURE_SSL_REDIRECT=True, SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO','https'), NEXOIT_TRUST_CADDY=True, SERVER_ACCESS_PROXY_IPS=[])
class ProxyBoundaryTests(TestCase):
    def test_direct_spoofed_https_and_ip_are_removed(self):
        with patch('panel.middleware.caddy_addresses', return_value={'172.20.0.4'}):
            client=Client(REMOTE_ADDR='172.20.0.9', HTTP_X_REAL_IP='192.0.2.8', HTTP_X_FORWARDED_PROTO='https')
            response=client.get(reverse('login'))
            self.assertEqual(response.status_code,301)
            self.assertEqual(response.wsgi_request.nexoit_client_ip,'172.20.0.9')
            self.assertNotIn('HTTP_X_REAL_IP',response.wsgi_request.META)
            self.assertNotIn('HTTP_X_FORWARDED_PROTO',response.wsgi_request.META)

    def test_caddy_passes_https_and_independent_login_clients(self):
        get_user_model().objects.create_user('testuser',password='not-real-password-123')
        with patch('panel.middleware.caddy_addresses', return_value={'172.20.0.4'}):
            for addr in ('192.0.2.10','192.0.2.11'):
                client=Client(REMOTE_ADDR='172.20.0.4', HTTP_X_REAL_IP=addr, HTTP_X_FORWARDED_PROTO='https')
                response=client.post(reverse('login'),{'username':'testuser','password':'wrong'})
                self.assertEqual(response.status_code,200)
                self.assertTrue(response.wsgi_request.is_secure())
                self.assertTrue(LoginAttempt.objects.filter(key=login_key('ip',addr),failures=1).exists())
            self.assertFalse(LoginAttempt.objects.filter(key=login_key('ip','172.20.0.4')).exists())
            invalid=Client(REMOTE_ADDR='172.20.0.4',HTTP_X_REAL_IP='192.0.2.10, 192.0.2.11',HTTP_X_FORWARDED_PROTO='https').get(reverse('login'))
            self.assertEqual(invalid.wsgi_request.nexoit_client_ip,'172.20.0.4')

    def test_only_local_healthcheck_can_use_direct_health_header(self):
        with patch('panel.middleware.caddy_addresses', return_value=set()) as resolve_caddy:
            client=Client(REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https')
            self.assertEqual(client.get(reverse('health')).status_code,200)
            self.assertEqual(client.get(reverse('login')).status_code,301)
            resolve_caddy.assert_not_called()
            external=Client(REMOTE_ADDR='192.0.2.3', HTTP_X_FORWARDED_PROTO='https')
            self.assertEqual(external.get(reverse('health')).status_code,301)


@override_settings(REQUIRE_ADMIN_MFA=False, SECURE_SSL_REDIRECT=False)
class RestoreUploadBoundaryTests(TestCase):
    def test_unauthorized_requests_rejected_before_body_parsing(self):
        from django.core.handlers.wsgi import WSGIRequest
        client = Client(enforce_csrf_checks=True)
        url = reverse('backup_restore')
        with patch.object(WSGIRequest, '_load_post_and_files', side_effect=AssertionError('body parsed before authorization')):
            self.assertEqual(client.post(url, {'action':'upload'}, secure=True).status_code,302)
            tech = get_user_model().objects.create_user('tech')
            client.force_login(tech)
            self.assertEqual(client.post(url, {'action':'upload'}, secure=True).status_code,403)
