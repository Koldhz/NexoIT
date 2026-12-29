import json
import io
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .backup_files import digest
from .connector_config import effective, encryption
from .models import BackupArtifact, BackupEvent, BackupJob
from types import SimpleNamespace
from scripts import restore_snapshot


@override_settings(SECURE_SSL_REDIRECT=False, REQUIRE_ADMIN_MFA=False)
class BackupRC7Tests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        settings_override = override_settings(DATA_DIR=self.data)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.admin = get_user_model().objects.create_superuser('rc7-admin')
        self.client.force_login(self.admin)

    def upload(self, options=''):
        token = json.dumps({'access_token':'demo-access','refresh_token':'demo-refresh','token_type':'Bearer'})
        return SimpleUploadedFile('rclone.conf', f'[demo]\ntype = drive\nscope = drive.file\ntoken = {token}\n{options}'.encode())

    @patch('panel.nexo_connectors.shutil.which', return_value='/usr/bin/rclone')
    def test_cloud_import_creates_remote_and_rejects_arbitrary_options(self, _):
        url = reverse('connector_config', args=['backup'])
        data = {'enabled':'on','provider':'gdrive','method':'rclone','cloud_folder':'NexoIT', 'cloud_config':self.upload('token_url = https://example.org\n')}
        self.assertContains(self.client.post(url, data, secure=True), 'opções avançadas')
        self.assertFalse((self.data/'rclone.conf').exists())
        data['cloud_config'] = self.upload()
        with patch('panel.cloud_backup.config_path', return_value=self.data/'rclone.conf'):
            self.assertRedirects(self.client.post(url, data, secure=True), reverse('backups'), fetch_redirect_response=False)
        cfg = effective('backup')
        self.assertTrue(cfg['destination'].startswith('nexoit-gdrive-'))
        self.assertTrue(cfg['destination'].endswith(':NexoIT'))
        self.assertNotIn('demo-refresh', str(cfg))
        self.assertIn('demo-refresh', (self.data/'rclone.conf').read_text())
        self.assertNotContains(self.client.get(url, secure=True), 'demo-refresh')

    def test_verified_download_size_status_and_permissions(self):
        job = BackupJob.objects.create(name='Local', target='NexoIT', auto_snapshot=True)
        folder = self.data/'verified-backups'; folder.mkdir()
        name = 'nexoit-'+'a'*32+'.sqlite3'; path=folder/name; path.write_bytes(b'test data')
        artifact = BackupArtifact.objects.create(job=job, filename=name, size_bytes=9, sha256=digest(path), created_at=timezone.now())
        BackupEvent.objects.create(job=job, kind='backup', source='snapshot', result='success', occurred_at=timezone.now())
        self.assertContains(self.client.get(reverse('backups')), 'Sucesso')
        self.assertContains(self.client.get(reverse('backup_history', args=[job.pk])), 'Baixar backup')
        url = reverse('backup_download', args=[job.pk, artifact.pk])
        response = self.client.get(url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(encryption('snapshot export').decrypt(response.content), b'test data')
        self.client.force_login(get_user_model().objects.create_user('rc7-tech'))
        self.assertEqual(self.client.get(url, secure=True).status_code,403)

    def test_manual_queue_persists_until_worker_completion(self):
        job = BackupJob.objects.create(name='Local', target='NexoIT', auto_snapshot=True)
        self.client.post(reverse('backup_run_now', args=[job.pk]))
        self.assertContains(self.client.get(reverse('backups')), 'Na fila')
        def result(command, pk):
            job.refresh_from_db()
            self.assertIsNotNone(job.run_requested_at)
            BackupEvent.objects.create(job=job, kind='backup', source='snapshot', result='success', occurred_at=timezone.now())
        with patch('panel.management.commands.run_due_local_backups.call_command', side_effect=result):
            call_command('run_due_local_backups')
        job.refresh_from_db()
        self.assertIsNone(job.run_requested_at)
        self.assertContains(self.client.get(reverse('backups')), 'Sucesso')

    def test_restore_validates_and_prepares_isolated_database(self):
        source=self.data/'origin.sqlite3'
        with closing(sqlite3.connect(source)) as db:
            db.executescript('''CREATE TABLE auth_user(id integer); CREATE TABLE django_migrations(id integer);
            CREATE TABLE django_session(session_key text); INSERT INTO django_session VALUES ('old');
            CREATE TABLE panel_backupjob(id integer, active integer, auto_snapshot integer, run_requested_at text, last_attempt_at text);
            INSERT INTO panel_backupjob VALUES(1,1,1,NULL,NULL);
            CREATE TABLE panel_backupartifact(id integer, filename text, local_deleted_at text);
            CREATE TABLE panel_syncstate(key text); INSERT INTO panel_syncstate VALUES ('backup-worker');''')
            db.commit()
        key='x'*96
        with override_settings(SECRET_KEY=key):
            encrypted=encryption('snapshot export').encrypt(source.read_bytes())
        candidate=self.data/'restore-123.sqlite3'
        with patch.object(restore_snapshot,'DATA',self.data), patch.object(restore_snapshot.sys,'stdin',SimpleNamespace(buffer=io.BytesIO(key.encode()+b'\n'+encrypted))):
            restore_snapshot.prepare(candidate)
        with closing(sqlite3.connect(candidate)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM django_session').fetchone()[0],0)
            self.assertIsNotNone(db.execute('SELECT run_requested_at FROM panel_backupjob').fetchone()[0])
        with closing(sqlite3.connect(source)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM django_session').fetchone()[0],1)
        # Aplique somente na instalação simulada, conservando o banco anterior.
        live=self.data/'nexoit.sqlite3'
        live.write_bytes(source.read_bytes())
        with patch.object(restore_snapshot,'DATA',self.data):
            restore_snapshot.apply(candidate)
        self.assertFalse(candidate.exists())
        self.assertTrue((self.data/'backups'/'before-restore-restore-123'/'nexoit.sqlite3').exists())
        with closing(sqlite3.connect(live)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM django_session').fetchone()[0],0)

    def test_agent_download_is_admin_only(self):
        response=self.client.get(reverse('agent_download'))
        self.assertEqual(response.status_code,200)
        self.assertIn('inventory_agent.py', response['Content-Disposition'])
        response.close()
        self.client.force_login(get_user_model().objects.create_user('device-tech'))
        self.assertEqual(self.client.get(reverse('agent_download')).status_code,403)
