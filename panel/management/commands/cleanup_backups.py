"""Retenção segura: excluímos somente arquivos rastreados, não fazemos limpeza por extensão."""
from datetime import timedelta
import subprocess
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from panel.models import BackupJob, BackupArtifact, BackupCopy, SyncState
from panel.connector_config import effective
from panel.backup_files import backup_lock, local_file, digest, destination_key
from panel.backup_transport import folder, remote, rclone, verify_remote
from panel.backup_errors import BackupFailure, explanation

def remove_known(path, checksum):
    # FileNotFound significa que já foi removido; outros erros de acesso não significam ausência.
    try:
        path.lstat()
    except FileNotFoundError:
        return
    if path.is_symlink() or digest(path) != checksum:
        raise BackupFailure('Limpeza suspensa: o arquivo não corresponde ao registro.')
    path.unlink()


class Command(BaseCommand):
    help = 'Aplica a retenção aos snapshots registrados depois de preservar o mais recente.'
    def add_arguments(self,parser):
        parser.add_argument('--scheduled',action='store_true')

    def handle(self,*args,**options):
        with backup_lock() as locked:
            if not locked:
                return
            job = BackupJob.objects.filter(active=True,auto_snapshot=True,retention_days__in=[30,60,90]).first()
            if not job:
                return
            now = timezone.now()
            cutoff = now-timedelta(days=job.retention_days)
            state,_ = SyncState.objects.get_or_create(key='backup-retention')
            if options.get('scheduled') and state.last_attempt and state.last_attempt > now-timedelta(minutes=60 if not state.error else 15):
                return
            state.last_attempt=now
            state.save(update_fields=['last_attempt'])
            try:
                local = job.artifacts.filter(local_deleted_at__isnull=True).order_by('-created_at','-pk')
                # Nunca remover o último snapshot, mesmo se exceder o prazo.
                newest = local.first()
                if newest:
                    candidates = list(local.exclude(pk=newest.pk).filter(created_at__lt=cutoff))
                    if candidates:
                        keep = local_file(newest)
                        if not keep.is_file() or digest(keep) != newest.sha256:
                            raise BackupFailure('Limpeza suspensa: a cópia local mais recente não pôde ser validada.')
                        for item in candidates:
                            path = local_file(item)
                            remove_known(path,item.sha256)
                            item.local_deleted_at=now
                            item.save(update_fields=['local_deleted_at'])
                config = effective('backup')
                if config:
                    key = destination_key(config)
                    copies = BackupCopy.objects.filter(artifact__job=job,destination_key=key,deleted_at__isnull=True).order_by('-artifact__created_at','-pk')
                    recent = copies.first()
                    if recent:
                        candidates = list(copies.exclude(pk=recent.pk).filter(artifact__created_at__lt=cutoff).select_related('artifact'))
                        if candidates:
                            name = local_file(recent.artifact).name+'.nexobak'
                            if config['method'] in ('folder','network'):
                                location = folder(config)
                                keep = location/name
                                if not keep.is_file() or digest(keep) != recent.sha256:
                                    raise BackupFailure('Limpeza remota suspensa: a cópia mais recente não pôde ser confirmada.')
                            else:
                                verify_remote(config,name,recent.sha256)
                            for item in candidates:
                                name = local_file(item.artifact).name+'.nexobak'
                                if config['method'] in ('folder','network'):
                                    path=location/name
                                    remove_known(path,item.sha256)
                                else:
                                    # deletefile remove somente o objeto exato criado por este NexoIT.
                                    verify_remote(config,name,item.sha256)
                                    rclone('deletefile',remote(config,name))
                                item.deleted_at=now
                                item.save(update_fields=['deleted_at'])
                SyncState.objects.filter(key='backup-retention').update(last_success=now,error='')
            except (OSError,ValueError,BackupFailure,subprocess.SubprocessError) as exc:
                message=explanation(exc)
                SyncState.objects.filter(key='backup-retention').update(error=message)
                raise CommandError(message) from None
