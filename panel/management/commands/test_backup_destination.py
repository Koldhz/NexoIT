"""Verifica o destino escolhido em segundo plano, sem bloquear a tela."""
import subprocess
from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from panel.connector_config import effective
from panel.models import SyncState
from panel.backup_errors import explanation, BackupFailure
from panel.backup_files import backup_lock
from panel.backup_transport import test_destination

class Command(BaseCommand):
    help = 'Executa o teste de destino solicitado pelo administrador.'
    def handle(self,*args,**kwargs):
        with backup_lock() as locked:
            if not locked:
                return
            config = effective('backup')
            if not config:
                return
            state,_ = SyncState.objects.get_or_create(key='backup-test')
            now = timezone.now()
            if state.last_success and not state.error:
                return
            if state.last_attempt and state.last_attempt > now-timedelta(minutes=15):
                return
            state.last_attempt = now
            state.save(update_fields=['last_attempt'])
            try:
                test_destination(config)
            except (OSError,ValueError,BackupFailure,subprocess.SubprocessError) as exc:
                message = explanation(exc)
                SyncState.objects.filter(key='backup-test').update(error=message,last_success=None)
                raise CommandError(message) from None
            SyncState.objects.filter(key='backup-test').update(error='',last_success=timezone.now())
