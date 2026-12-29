"""Regression coverage for domain changes: validation, permissions and queue lifecycle."""
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from . import domain_queue


@override_settings(SECURE_SSL_REDIRECT=False, REQUIRE_ADMIN_MFA=False, LOCAL_TEST_MODE=False)
class DomainTests(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.settings_override = override_settings(DATA_DIR=Path(self.folder.name))
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.admin = get_user_model().objects.create_superuser('domain-admin', password='test-domain-secret-123')
        self.tech = get_user_model().objects.create_user('domain-tech')
        self.url = reverse('domain_settings')
        self.data = {'domain': 'panel.example.com', 'action': 'apply', 'acknowledge': 'yes', 'password': 'test-domain-secret-123'}

    def test_domain_validation(self):
        self.assertEqual(domain_queue.normalize_domain(' Panel.Example.COM '), 'panel.example.com')
        for value in ('https://panel.example.com','example.com:443','example.com/path','127.0.0.1','foo.local','foo.test','foo.-com','foo.com;id','foo.com\nbar.com', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                domain_queue.normalize_domain(value)

    def test_queue_lifecycle_and_no_duplicate(self):
        self.assertFalse(domain_queue.ready())
        self.assertEqual(domain_queue.claim(), '')
        self.assertTrue(domain_queue.ready())
        job = domain_queue.enqueue('panel.example.com', self.admin.pk)
        with self.assertRaises(ValueError):
            domain_queue.enqueue('other.example.com', self.admin.pk)
        self.assertEqual(domain_queue.claim(), job['id']+' panel.example.com')
        self.assertEqual(domain_queue.claim(), '')
        with self.assertRaises(ValueError):
            domain_queue.finish('a'*32, 'success')
        domain_queue.finish(job['id'], 'success')
        self.assertEqual(domain_queue.state()['status'], 'success')
        job = domain_queue.enqueue('other.example.com', self.admin.pk)
        with patch.object(domain_queue.time, 'time', return_value=time.time()+700):
            self.assertEqual(domain_queue.claim(), '')
        self.assertEqual(domain_queue.state()['status'], 'expired')
        job=domain_queue.enqueue('other.example.com', self.admin.pk)
        domain_queue.claim()
        with patch.object(domain_queue.time, 'time', return_value=time.time()+1900):
            self.assertEqual(domain_queue.claim(), '')
        self.assertEqual(domain_queue.state()['status'], 'failed')

    def test_admin_https_reauthentication_and_dns(self):
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 302)
        self.client.force_login(self.tech)
        self.assertEqual(self.client.post(self.url, self.data, secure=True).status_code, 403)
        self.client.force_login(self.admin)
        domain_queue.claim()
        with patch('panel.nexo_domain.dns_lookup', return_value=['192.0.2.1']):
            self.assertContains(self.client.get(self.url, secure=True), 'Endereço e domínio')
            self.assertContains(self.client.post(self.url, {**self.data,'action':'check'}, secure=True), '192.0.2.1')
            self.assertFalse(domain_queue.state())
            self.client.post(self.url, self.data, secure=False)
            self.client.post(self.url, {**self.data,'password':'wrong'}, secure=True)
            self.client.post(self.url, {**self.data,'acknowledge':''}, secure=True)
            self.assertFalse(domain_queue.state())
            response = self.client.post(self.url, self.data, secure=True)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(domain_queue.state()['status'],'queued')
            self.assertContains(self.client.get(self.url, secure=True), 'Aguardando')

    def test_ipv6_only_and_csrf_rejected(self):
        self.client.force_login(self.admin)
        domain_queue.claim()
        with patch('panel.nexo_domain.dns_lookup', return_value=['2001:db8::1']):
            self.client.post(self.url, self.data, secure=True)
        self.assertFalse(domain_queue.state())
        self.client.handler.enforce_csrf_checks=True
        self.assertEqual(self.client.post(self.url, self.data, secure=True).status_code,403)
