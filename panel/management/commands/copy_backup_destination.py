"""Copia snapshots registrados, mantendo prova separada da execução local."""
import subprocess
from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.db import transaction
from panel.connector_config import effective
from panel.models import SyncState, BackupArtifact, BackupCopy, BackupEvent
from panel.backup_files import local_file, destination_key, backup_lock
from panel.backup_errors import explanation, BackupFailure
from panel.backup_transport import copy_snapshot

class Command(BaseCommand):
    help = 'Envia um snapshot verificado pendente para o destino autorizado.'

    def handle(self,*args,**options):
        with backup_lock() as locked:
            if not locked:
                return
            config = effective('backup')
            if not config:
                return
            state, _ = SyncState.objects.get_or_create(key='backup-copy')
            if state.error and state.last_attempt and state.last_attempt>timezone.now()-timedelta(minutes=15):
                return
            test = SyncState.objects.filter(key='backup-test').first()
            if not test or not test.last_success or test.error:
                return
            key = destination_key(config)
            done = BackupCopy.objects.filter(destination_key=key).values('artifact_id')
            artifact = BackupArtifact.objects.filter(job__active=True, job__auto_snapshot=True, local_deleted_at__isnull=True).exclude(pk__in=done).order_by('-created_at').first()
            if not artifact:
                recent = BackupCopy.objects.filter(destination_key=key,deleted_at__isnull=True).order_by('-copied_at').first()
                if recent and not state.last_success and not state.error:
                    SyncState.objects.filter(key='backup-copy').update(last_success=recent.copied_at)
                return
            state.last_attempt = timezone.now()
            state.save(update_fields=['last_attempt'])
            try:
                checksum = copy_snapshot(config,artifact,local_file(artifact))
            except (OSError,ValueError,BackupFailure,subprocess.SubprocessError) as exc:
                message = explanation(exc)
                with transaction.atomic():
                    SyncState.objects.filter(key='backup-copy').update(error=message)
                    BackupEvent.objects.create(job=artifact.job,kind='backup',source='copy',result='failure',occurred_at=timezone.now(),notes=message)
                raise CommandError(message) from None
            now = timezone.now()
            with transaction.atomic():
                BackupCopy.objects.update_or_create(artifact=artifact,destination_key=key,
                    defaults={'sha256':checksum,'copied_at':now,'deleted_at':None})
                SyncState.objects.filter(key='backup-copy').update(last_success=now,error='')
                BackupEvent.objects.create(job=artifact.job,kind='backup',source='copy',result='success',occurred_at=now,notes='Cópia criptografada confirmada no destino configurado. '+artifact.filename)
