import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from panel import restore_queue
from panel.connector_config import encryption

@override_settings(SECURE_SSL_REDIRECT=False, REQUIRE_ADMIN_MFA=False, LOCAL_TEST_MODE=False)
class RestoreRC8Tests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        override = override_settings(DATA_DIR=self.data)
        override.enable()
        self.addCleanup(override.disable)
        self.admin = get_user_model().objects.create_superuser('restore-admin', password='Test-restore-42!')
        self.client.force_login(self.admin)
        self.url = reverse('backup_restore')
        restore_queue.heartbeat()
        source = self.data / 'origin.sqlite3'
        with closing(sqlite3.connect(source)) as db:
            db.executescript("""
                CREATE TABLE auth_user(id integer, is_superuser integer, is_active integer);
                INSERT INTO auth_user VALUES(1,1,1);
                CREATE TABLE django_migrations(id integer);
                CREATE TABLE django_session(session_key text);
                CREATE TABLE panel_backupjob(id integer, active integer, auto_snapshot integer, run_requested_at text, last_attempt_at text);
                CREATE TABLE panel_backupartifact(id integer, filename text, local_deleted_at text);
                CREATE TABLE panel_syncstate(key text);
            """)
            db.commit()
        self.key = b'x'*96
        with override_settings(SECRET_KEY=self.key.decode()):
            self.payload = encryption('snapshot export').encrypt(source.read_bytes())

    def upload(self, key=None):
        return self.client.post(self.url, {'action':'stage','backup':SimpleUploadedFile('copy.nexobak',self.payload), 'key':SimpleUploadedFile('recovery.key',key or self.key)}, secure=True)

    def test_validate_confirm_claim_and_finish(self):
        self.assertContains(self.client.get(self.url, secure=True), 'Validar backup')
        self.assertRedirects(self.upload(),self.url, fetch_redirect_response=False)
        state=restore_queue.read_state()
        job=state['id']
        self.assertEqual(state['status'],'validated')
        self.assertNotIn(self.key,(restore_queue.inbox()/'key.enc').read_bytes())
        self.assertFalse((restore_queue.inbox()/'validation.sqlite3').exists())
        self.assertEqual(restore_queue.claim(),'')
        self.assertContains(self.client.post(self.url,{'action':'confirm','job_id':job,'password':'wrong','confirmation':'RESTAURAR'},secure=True),'RST-VALIDATION')
        self.assertEqual(restore_queue.read_state()['status'],'validated')
        self.assertRedirects(self.client.post(self.url,{'action':'confirm','job_id':job,'password':'Test-restore-42!','confirmation':'RESTAURAR'},secure=True),self.url,fetch_redirect_response=False)
        self.assertEqual(restore_queue.claim(),job)
        self.assertEqual(restore_queue.claim(),'')
        self.assertEqual(restore_queue.export(job,'key'),self.key+b'\n')
        self.assertEqual(restore_queue.export(job,'backup'),self.payload)
        restore_queue.finish(job,'success')
        self.assertFalse((restore_queue.inbox()/'key.enc').exists())
        self.assertContains(self.client.get(self.url,secure=True),'Banco restaurado')
        self.assertTrue(get_user_model().objects.filter(pk=self.admin.pk).exists())

    def test_wrong_key_and_cancel(self):
        self.assertContains(self.upload(b'z'*96),'RST-KEY')
        self.assertFalse((restore_queue.inbox()/'backup.nexobak').exists())
        self.assertRedirects(self.upload(),self.url,fetch_redirect_response=False)
        job=restore_queue.read_state()['id']
        self.assertRedirects(self.client.post(self.url,{'action':'cancel','job_id':job},secure=True),self.url,fetch_redirect_response=False)
        self.assertEqual(restore_queue.read_state()['status'],'cancelled')
        self.assertFalse((restore_queue.inbox()/'backup.nexobak').exists())

    def test_permissions_and_review(self):
        self.client.force_login(get_user_model().objects.create_user('restore-tech'))
        self.assertEqual(self.client.get(self.url,secure=True).status_code,403)
        self.client.force_login(self.admin)
        marker=self.data/'restore-review-required'
        marker.touch()
        self.assertContains(self.client.get(self.url,secure=True),'Reativar integrações')
        self.assertRedirects(self.client.post(self.url,{'action':'resume','review':'yes'},secure=True),self.url,fetch_redirect_response=False)
        self.assertFalse(marker.exists())
    def test_recovery_key_export_requires_secure_password_and_acknowledgement(self):
        from django.conf import settings
        url=reverse('backup_recovery_key')
        self.assertNotContains(self.client.get(url,secure=True),settings.SECRET_KEY)
        self.assertNotContains(self.client.post(url,{'password':'invalid','acknowledge':'yes'},secure=True),settings.SECRET_KEY)
        response=self.client.post(url,{'password':'Test-restore-42!','acknowledge':'yes'},secure=True)
        self.assertEqual(response.content,settings.SECRET_KEY.encode()+b'\n')
        self.assertIn('attachment',response['Content-Disposition'])
        self.assertIn('no-store',response['Cache-Control'])
        self.client.force_login(get_user_model().objects.create_user('key-tech'))
        self.assertEqual(self.client.get(url,secure=True).status_code,403)

    def test_same_installation_uses_current_key_and_history_survives_next_job(self):
        from django.conf import settings
        from panel.connector_config import encryption
        same=encryption('snapshot export').encrypt((self.data/'origin.sqlite3').read_bytes())
        response=self.client.post(self.url,{'action':'stage','backup':SimpleUploadedFile('same.nexobak',same)},secure=True)
        self.assertRedirects(response,self.url,fetch_redirect_response=False)
        first=restore_queue.read_state()['id']
        restore_queue.confirm(first,self.admin.pk)
        self.assertEqual(restore_queue.claim(),first)
        self.assertEqual(restore_queue.export(first,'key'),settings.SECRET_KEY.encode()+b'\n')
        restore_queue.finish(first,'success')
        self.assertRedirects(self.upload(),self.url,fetch_redirect_response=False)
        second=restore_queue.read_state()['id']
        restore_queue.confirm(second,self.admin.pk)
        restore_queue.claim()
        restore_queue.finish(second,'failed')
        rows=restore_queue.history()
        self.assertEqual([item['status'] for item in rows],['failed','success'])
        self.assertContains(self.client.get(reverse('backup_restore_history'),secure=True),'Sucesso')
        self.assertContains(self.client.get(reverse('backup_restore_history'),secure=True),'RST-FAIL')

    def test_agent_installers_are_admin_only_and_have_expected_formats(self):
        for platform,magic in [('windows',b'MZ'),('linux',b'!<arch>\n')]:
            url=reverse('agent_installer',args=[platform])
            response=self.client.get(url,secure=True)
            self.assertEqual(response.status_code,200)
            self.assertTrue(b''.join(response.streaming_content).startswith(magic))
            response.close()
        self.client.force_login(get_user_model().objects.create_user('agent-tech'))
        self.assertEqual(self.client.get(reverse('agent_installer',args=['windows']),secure=True).status_code,403)
