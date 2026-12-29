from pathlib import Path
import tempfile
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from panel.backup_files import digest
from panel.connector_config import effective, encryption, save
from panel.models import BackupJob, ConnectorConfig, SyncState, BackupArtifact

@override_settings(SECURE_SSL_REDIRECT=False, REQUIRE_ADMIN_MFA=False)
class ConnectorTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('connector-admin')
        self.tech = get_user_model().objects.create_user('connector-tech')
        self.client.force_login(self.admin)

    def test_kuma_derives_endpoints_and_rejects_wrong_url(self):
        url = reverse('connector_config', args=['monitoring'])
        self.client.force_login(self.tech)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(url, {'enabled':'on','page':'http://192.0.2.10:3001'}).status_code, 200)
        self.assertFalse(ConnectorConfig.objects.exists())
        self.assertRedirects(self.client.post(url, {'enabled':'on','page':'http://192.0.2.10:3001/status/ti'}), reverse('monitoring'))
        cfg = effective('monitoring')
        self.assertEqual(cfg['KUMA_HEARTBEAT_URL'], 'http://192.0.2.10:3001/api/status-page/heartbeat/ti')
        self.assertEqual(cfg['KUMA_STATUS_URL'], 'http://192.0.2.10:3001/api/status-page/ti')

    def test_ticket_credentials_encrypted_not_rendered_and_disable(self):
        url = reverse('connector_config', args=['osticket'])
        data = {'enabled':'on','OSTICKET_URL':'https://example.org','OSTICKET_HOST':'192.0.2.20','OSTICKET_PORT':3306,
                'OSTICKET_NAME':'osticket','OSTICKET_USER':'reader','OSTICKET_PASSWORD':'example-secret-case',
                'OSTICKET_PREFIX':'ost_','OSTICKET_TIME_ZONE':'UTC'}
        self.assertRedirects(self.client.post(url, data),reverse('tickets'))
        self.assertNotIn(data['OSTICKET_PASSWORD'], ConnectorConfig.objects.get().encrypted)
        self.assertEqual(effective('osticket')['OSTICKET_PASSWORD'], data['OSTICKET_PASSWORD'])
        self.assertNotContains(self.client.get(url), data['OSTICKET_PASSWORD'])
        self.assertRedirects(self.client.post(url, {}),reverse('tickets'))
        self.assertFalse(effective('osticket')['OSTICKET_HOST'])

    def test_backup_default_and_encrypted_copy_recovery(self):
        with tempfile.TemporaryDirectory() as staging, tempfile.TemporaryDirectory() as destination, override_settings(DATA_DIR=Path(staging)):
            directory = Path(staging)/'verified-backups'
            directory.mkdir()
            source = directory/('nexoit-'+'a'*32+'.sqlite3')
            source.write_bytes(b'test-snapshot')
            url = reverse('connector_config', args=['backup'])
            self.assertRedirects(self.client.post(url, {'enabled':'on','provider':'onedrive','method':'folder','destination':destination}),reverse('backups'))
            self.assertTrue(BackupJob.objects.filter(auto_snapshot=True, active=True).exists())
            BackupArtifact.objects.create(job=BackupJob.objects.get(auto_snapshot=True),filename=source.name,size_bytes=source.stat().st_size,sha256=digest(source),created_at=timezone.now())
            call_command('test_backup_destination')
            call_command('copy_backup_destination')
            copies = list(Path(destination).glob('*.nexobak'))
            self.assertEqual(len(copies),1)
            self.assertNotIn(b'test-snapshot',copies[0].read_bytes())
            self.assertEqual(encryption('snapshot export').decrypt(copies[0].read_bytes()),b'test-snapshot')
            self.assertIsNotNone(SyncState.objects.get(key='backup-copy').last_success)
            restored = Path(staging)/'restored.sqlite3'
            call_command('recover_backup_copy',str(copies[0]),str(restored))
            self.assertEqual(restored.read_bytes(),source.read_bytes())

    def test_dashboard_nav_and_retired_access(self):
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'icon-chart')
        self.assertContains(response, 'dashboard-spaced')
        self.assertNotContains(response, 'Acessos aos servidores')
        self.assertNotContains(response, 'server-access.js')
        self.assertEqual(self.client.get(reverse('server_access')).status_code, 404)
        self.assertContains(self.client.get(reverse('knowledge')), 'Novo artigo')
