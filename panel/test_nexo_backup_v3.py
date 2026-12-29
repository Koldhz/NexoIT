"""Testes do calendário, destino, retenção e falhas sem tocar dados ou rede reais."""
import errno
import hashlib
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, date, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .backup_schedule import occurrence, due
from .backup_files import digest, destination_key, backup_lock
from .backup_errors import explanation, BackupFailure, rclone_error
from .connector_config import save
from .models import BackupJob, BackupEvent, BackupArtifact, BackupCopy, SyncState

TZ = ZoneInfo('America/Sao_Paulo')
def instant(y,m,d,h=2):
    return datetime(y,m,d,h,tzinfo=TZ)

@override_settings(TIME_ZONE='America/Sao_Paulo')
class ScheduleTests(SimpleTestCase):
    def job(self,mode,**kw):
        return BackupJob(schedule_mode=mode,schedule_time=time(2),**kw)

    def test_daily_not_before_time_and_catchup(self):
        job=self.job('daily',schedule_since=instant(2026,12,28,0))
        self.assertIsNone(occurrence(job,instant(2026,12,28,1)))
        self.assertTrue(due(job,instant(2026,12,28,3),None))
        self.assertFalse(due(job,instant(2026,12,28,4),instant(2026,12,28,3)))
        self.assertEqual(occurrence(job,instant(2026,12,28,3),True),instant(2026,12,29))
        self.assertTrue(due(job,instant(2026,12,31,3),instant(2026,12,28,3)))

    def test_weekly_days_and_fortnightly_anchor(self):
        job=self.job('weekly',schedule_weekdays=[0,4])
        self.assertEqual(occurrence(job,instant(2026,12,29),True),instant(2027,1,1))
        job=self.job('fortnightly',schedule_anchor=date(2026,12,28))
        self.assertEqual(occurrence(job,instant(2026,12,28,3),True),instant(2027,1,11))
        self.assertIsNone(occurrence(job,instant(2026,12,27)))

    def test_monthly_clamps_and_leap_year(self):
        job=self.job('monthly',schedule_monthday=31)
        self.assertEqual(occurrence(job,instant(2028,2,1),True),instant(2028,2,29))
        self.assertEqual(occurrence(job,instant(2027,2,1),True),instant(2027,2,28))

    def test_error_classification(self):
        self.assertIn('Espaço insuficiente',explanation(OSError(errno.ENOSPC,'secret')))
        self.assertIn('Acesso negado',explanation(PermissionError('secret')))
        self.assertNotIn('secret',explanation(OSError('secret')))
        self.assertIn('Cota',str(rclone_error('storage quota exceeded sensitive-url')))

@override_settings(SECURE_SSL_REDIRECT=False,REQUIRE_ADMIN_MFA=False)
class BackupPipelineTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.data=self.base/'data';self.data.mkdir()
        self.dest=self.base/'network-test';self.dest.mkdir()
        self.override=override_settings(DATA_DIR=self.data)
        self.override.enable();self.addCleanup(self.override.disable)
        self.job=BackupJob.objects.create(name='NexoIT',target='DB',auto_snapshot=True,schedule_mode='daily',retention_days=30)
        self.user=get_user_model().objects.create_superuser('backup-admin')
        self.tech=get_user_model().objects.create_user('backup-tech')
        self.client.force_login(self.user)

    def artifact(self,letter,days):
        folder=self.data/'verified-backups';folder.mkdir(exist_ok=True)
        name='nexoit-'+letter*32+'.sqlite3'
        path=folder/name;path.write_bytes(('snapshot'+letter).encode())
        return BackupArtifact.objects.create(job=self.job,filename=name,size_bytes=path.stat().st_size,sha256=digest(path),created_at=timezone.now()-timedelta(days=days)),path

    def configure(self):
        cfg={'enabled':True,'provider':'local','method':'folder','destination':str(self.dest)}
        save('backup',cfg)
        call_command('test_backup_destination')
        return cfg

    def test_real_sqlite_snapshot_and_low_space(self):
        source=self.data/'source.sqlite3'
        with closing(sqlite3.connect(source)) as db:
            db.execute('create table example (id integer primary key, value text)')
            db.execute("insert into example values(1,'fixture')")
            db.commit()
        fake=SimpleNamespace(DATA_DIR=self.data,DATABASES={'default':{'NAME':source}})
        with patch('panel.management.commands.verified_backup.settings',fake):
            call_command('verified_backup',self.job.pk)
            item=BackupArtifact.objects.get()
            backup=self.data/'verified-backups'/item.filename
            with closing(sqlite3.connect(backup)) as db:
                self.assertEqual(db.execute('select value from example').fetchone(),('fixture',))
            with patch('panel.backup_errors.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
                with self.assertRaisesMessage(CommandError,'Espaço insuficiente'):
                    call_command('verified_backup',self.job.pk)
        self.assertTrue(backup.exists())
        self.assertEqual(BackupArtifact.objects.count(),1)
        self.assertIn('Espaço insuficiente',BackupEvent.objects.filter(result='failure').first().notes)
        self.assertContains(self.client.get(reverse('backups')),'Espaço insuficiente')

    def test_network_copy_failure_then_retry_and_history(self):
        a,path=self.artifact('a',0)
        self.configure()
        with patch('panel.backup_errors.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
            with self.assertRaisesMessage(CommandError,'Espaço insuficiente'):
                call_command('copy_backup_destination')
        self.assertTrue(path.exists())
        self.assertFalse(BackupCopy.objects.exists())
        self.assertContains(self.client.get(reverse('backups')),'Espaço insuficiente')
        self.assertEqual(BackupEvent.objects.filter(source='copy',result='failure').count(),1)
        self.assertRedirects(self.client.post(reverse('backup_test')),reverse('backups'))
        call_command('test_backup_destination')
        call_command('copy_backup_destination')
        self.assertEqual(BackupCopy.objects.count(),1)
        self.assertTrue((self.dest/(a.filename+'.nexobak')).exists())
        self.assertFalse(SyncState.objects.get(key='backup-copy').error)
        call_command('copy_backup_destination')
        self.assertEqual(BackupEvent.objects.filter(source='copy',result='success').count(),1)

    def test_retention_only_owned_files_and_last_copy(self):
        old,oldpath=self.artifact('a',31)
        current,newpath=self.artifact('b',1)
        unowned=oldpath.parent/'snapshot-original.sqlite3';unowned.write_bytes(b'not ours')
        cfg=self.configure()
        # Copy both recorded artifacts; each command handles one.
        call_command('copy_backup_destination')
        call_command('copy_backup_destination')
        outside=self.dest/'unrelated.nexobak';outside.write_bytes(b'not ours')
        call_command('cleanup_backups')
        self.assertFalse(oldpath.exists())
        self.assertTrue(newpath.exists() and unowned.exists() and outside.exists())
        self.assertFalse((self.dest/(old.filename+'.nexobak')).exists())
        self.assertTrue((self.dest/(current.filename+'.nexobak')).exists())
        old.refresh_from_db()
        self.assertIsNotNone(old.local_deleted_at)
        self.assertIsNotNone(old.copies.get(destination_key=destination_key(cfg)).deleted_at)
        current.created_at=timezone.now()-timedelta(days=100);current.save(update_fields=['created_at'])
        call_command('cleanup_backups')
        self.assertTrue(newpath.exists())

    def test_retention_refuses_corrupted_latest(self):
        old,path=self.artifact('a',40)
        recent,newpath=self.artifact('b',1)
        newpath.write_bytes(b'corrupt')
        with self.assertRaisesMessage(CommandError,'Limpeza suspensa'):
            call_command('cleanup_backups')
        self.assertTrue(path.exists())

    def test_destination_unavailable_and_permissions(self):
        self.client.force_login(self.tech)
        self.assertEqual(self.client.post(reverse('backup_test')).status_code,403)
        self.assertEqual(self.client.post(reverse('backup_run_now',args=[self.job.pk])).status_code,403)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('backup_test')).status_code,405)
        save('backup',{'enabled':True,'method':'network','provider':'network','destination':str(self.base/'missing')})
        with self.assertRaisesMessage(CommandError,'Destino não encontrado'):
            call_command('test_backup_destination')
        self.assertContains(self.client.get(reverse('backups')),'Destino não encontrado')
        self.assertRedirects(self.client.post(reverse('backup_run_now',args=[self.job.pk])),reverse('backups'))
        self.job.refresh_from_db()
        self.assertIsNotNone(self.job.run_requested_at)

    def test_schedule_form_saves_weekdays_and_retention(self):
        url=reverse('backup_edit',args=[self.job.pk])
        response=self.client.post(url,{'name':'NexoIT','target':'DB','active':'on','auto_snapshot':'on',
            'schedule_mode':'weekly','schedule_time':'22:30','schedule_weekdays':['1','4'],'retention_days':'60'})
        self.assertRedirects(response,reverse('backups'))
        self.job.refresh_from_db()
        self.assertEqual(self.job.schedule_weekdays,[1,4])
        self.assertEqual(self.job.schedule_time,time(22,30))
        self.assertEqual(self.job.retention_days,60)
        self.assertContains(self.client.get(url),'Dias da semana')


    def test_lock_excludes_second_worker(self):
        with backup_lock() as first:
            self.assertTrue(first)
            with backup_lock() as second:
                self.assertFalse(second)
        with backup_lock() as next_lock:
            self.assertTrue(next_lock)

    def test_rclone_verification_never_accepts_missing_hash(self):
        from .backup_transport import verify_remote
        cfg={'destination':'test:dedicated'}
        checksum='c'*64
        with patch('panel.backup_transport.rclone',return_value=checksum+'  test.nexobak') as cli:
            verify_remote(cfg,'test.nexobak',checksum)
            cli.assert_called_once_with('hashsum','SHA256','test:dedicated/test.nexobak','--download')
        with patch('panel.backup_transport.rclone',return_value=''):
            with self.assertRaisesMessage(BackupFailure,'SHA-256'):
                verify_remote(cfg,'test.nexobak',checksum)

    def test_network_mode_requires_real_network_mount(self):
        from .backup_transport import folder
        with self.assertRaisesMessage(BackupFailure,'não é um compartilhamento' if __import__('os').name=='nt' else 'montagem'):
            folder({'method':'network','destination':str(self.dest)})
