"""Gera uma cópia SQLite consistente, valida e só então registra o artefato."""
import os
import sqlite3
import tempfile
import uuid
from contextlib import closing
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from panel.models import BackupEvent, BackupJob, BackupArtifact
from panel.backup_errors import require_space, explanation, BackupFailure
from panel.backup_files import digest


class Command(BaseCommand):
    help = 'Gera e valida snapshot SQLite local para uma rotina de backup ativa.'
    def add_arguments(self, parser):
        parser.add_argument('job_id', type=int)

    def handle(self, *args, **options):
        job = BackupJob.objects.filter(pk=options['job_id'], active=True, auto_snapshot=True).first()
        if job is None:
            raise CommandError('Rotina automática inexistente ou desativada.')
        source = Path(settings.DATABASES['default']['NAME'])
        directory = settings.DATA_DIR / 'verified-backups'
        temp = None
        try:
            directory.mkdir(mode=0o700, exist_ok=True)
            if not source.is_file():
                raise BackupFailure('Banco de dados local não encontrado.')
            # Reserve espaço para o snapshot completo e para o registro de resultado no banco.
            wal = Path(str(source)+'-wal')
            require_space(directory, source.stat().st_size + (wal.stat().st_size if wal.exists() else 0))
            fd, name = tempfile.mkstemp(prefix='snapshot-', suffix='.partial', dir=directory)
            os.close(fd)
            temp = Path(name)
            with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as origin:
                with closing(sqlite3.connect(temp)) as copy:
                    origin.backup(copy)
                    if copy.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                        raise BackupFailure('Snapshot reprovado na verificação de integridade.')
                    if copy.execute('PRAGMA foreign_key_check').fetchone() is not None:
                        raise BackupFailure('Snapshot reprovado na verificação de chaves estrangeiras.')
            target = directory / ('nexoit-'+uuid.uuid4().hex+'.sqlite3')
            size, checksum = temp.stat().st_size, digest(temp)
            os.rename(temp, target)
        except (OSError, sqlite3.Error, ValueError, BackupFailure) as exc:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
            message = explanation(exc)
            try:
                BackupEvent.objects.create(job=job, kind='backup', result='failure', source='snapshot', occurred_at=timezone.now(), notes=message)
            finally:
                raise CommandError(message) from None
        # Se o registro falhar, o arquivo continua no disco e jamais será removido pela retenção.
        now = timezone.now()
        with transaction.atomic():
            BackupArtifact.objects.create(job=job, filename=target.name, size_bytes=size, sha256=checksum, created_at=now)
            BackupEvent.objects.create(job=job, kind='backup', result='success', source='snapshot', occurred_at=now,
                notes=f'Snapshot validado, {size/1048576:.2f} MiB. {target.name}')
        self.stdout.write(f'Snapshot validado: {target.name}')
