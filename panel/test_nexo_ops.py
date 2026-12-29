from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import BackupJob, BackupEvent, NetworkAsset, AuditEvent
from .nexo_ops import backup_rows, backup_status


@override_settings(SECURE_SSL_REDIRECT=False)
class NexoOperationsTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin')
        self.tech = get_user_model().objects.create_user('tech')
        self.job = BackupJob.objects.create(name='Dados', target='Banco', frequency_hours=24)

    def test_permissions_and_record_history(self):
        self.assertEqual(self.client.get(reverse('backups')).status_code, 302)
        self.client.force_login(self.tech)
        self.assertEqual(self.client.get(reverse('backup_new')).status_code, 403)
        self.assertContains(self.client.get(reverse('backups')), 'Sem registro')
        data = {'kind':'backup', 'result':'success', 'occurred_at':timezone.localtime().strftime('%Y-%m-%dT%H:%M'), 'notes':'Conferido'}
        self.assertRedirects(self.client.post(reverse('backup_record', args=[self.job.pk]), data), reverse('backup_history', args=[self.job.pk]))
        self.assertEqual(BackupEvent.objects.get().actor, self.tech)
        self.assertContains(self.client.get(reverse('backups')), 'Em dia')
        self.assertTrue(AuditEvent.objects.filter(actor=self.tech, action='Resultado de backup registrado').exists())
        data['occurred_at'] = (timezone.localtime()+timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        self.assertEqual(self.client.post(reverse('backup_record', args=[self.job.pk]), data).status_code, 200)
        self.assertEqual(BackupEvent.objects.count(), 1)

    def test_age_failure_and_restore_are_independent(self):
        now = timezone.now()
        BackupEvent.objects.create(job=self.job, kind='backup', result='success', occurred_at=now-timedelta(hours=25))
        BackupEvent.objects.create(job=self.job, kind='restore', result='success', occurred_at=now)
        self.assertEqual(backup_status(backup_rows().get(), now)[0], 'Atrasado')
        BackupEvent.objects.create(job=self.job, kind='backup', result='failure', occurred_at=now)
        self.assertEqual(backup_status(backup_rows().get(), now)[0], 'Falha')

    def test_automatic_snapshot_claim_ignores_manual_evidence(self):
        from .management.commands.run_due_local_backups import claim_due
        now = timezone.now()
        self.job.auto_snapshot = True
        self.job.save()
        BackupEvent.objects.create(job=self.job, kind='backup', result='success', occurred_at=now)
        self.assertEqual(backup_status(backup_rows().get(), now)[0], 'Sem registro')
        self.assertEqual(claim_due(now), self.job.pk)
        self.assertIsNone(claim_due(now+timedelta(minutes=1)))
        BackupEvent.objects.create(job=self.job, kind='backup', source='snapshot', result='success', occurred_at=now)
        self.assertIsNone(claim_due(now+timedelta(minutes=16)))
        self.assertEqual(claim_due(now+timedelta(hours=25)), self.job.pk)

    def test_network_validation_and_delete_boundary(self):
        self.client.force_login(self.tech)
        url = reverse('network_new')
        data = {'name':'Switch', 'kind':'switch', 'site':'Unidade A', 'address':'192.0.2.10', 'vlan':100}
        self.assertRedirects(self.client.post(url,data), reverse('network'))
        self.assertEqual(self.client.post(url,data).status_code, 200)
        self.assertEqual(NetworkAsset.objects.count(),1)
        self.assertEqual(self.client.post(url,{**data,'site':'Unidade B','vlan':4095}).status_code, 200)
        self.assertEqual(self.client.post(url,{**data,'site':'Unidade B','address':'invalid'}).status_code, 200)
        pk = NetworkAsset.objects.get().pk
        delete = reverse('network_delete', args=[pk])
        self.assertEqual(self.client.post(delete).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.assertRedirects(self.client.post(delete), reverse('network'))
        self.assertFalse(NetworkAsset.objects.exists())
