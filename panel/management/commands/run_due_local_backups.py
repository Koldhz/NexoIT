"""Reserva a execução em uma transação e respeita o calendário configurado."""
from datetime import timedelta
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from panel.models import BackupJob, BackupEvent
from panel.backup_schedule import due
from panel.backup_files import backup_lock


def claim_due(now):
    with transaction.atomic():
        job = BackupJob.objects.filter(active=True, auto_snapshot=True).first()
        if not job:
            return None
        if job.last_attempt_at and job.last_attempt_at > now-timedelta(minutes=15):
            # O bloqueio de arquivo impede sobreposição; o intervalo evita repetição automática em falha.
            if not job.run_requested_at or job.run_requested_at <= job.last_attempt_at:
                return None
        last_success = job.events.filter(kind='backup', source='snapshot', result='success').first()
        # Um pedido que sobreviveu a uma interrupção deve ser retomado após o intervalo.
        requested = bool(job.run_requested_at)
        if not requested and not due(job, now, last_success.occurred_at if last_success else None):
            return None
        job.last_attempt_at = now
        job.save(update_fields=['last_attempt_at'])
        return job.pk


class Command(BaseCommand):
    help = 'Executa o snapshot local quando chegar o horário ou houver solicitação manual.'
    def handle(self, *args, **opts):
        with backup_lock() as locked:
            if not locked:
                return
            started = timezone.now()
            pk = claim_due(started)
            if pk is not None:
                try:
                    call_command('verified_backup', pk)
                except Exception as exc:
                    # verified_backup normalmente registra a falha. Se ocorreu antes desse registro,
                    # não deixe o operador sem resultado nem exponha conteúdo de exceções.
                    if not BackupEvent.objects.filter(job_id=pk, source='snapshot', occurred_at__gte=started).exists():
                        BackupEvent.objects.create(job_id=pk, kind='backup', source='snapshot', result='failure',
                            occurred_at=timezone.now(), notes='Falha ao executar o snapshot. Consulte o worker e tente novamente.')
                    raise
                finally:
                    # O pedido só sai da fila depois do término, inclusive quando falha.
                    BackupJob.objects.filter(pk=pk, run_requested_at__lte=started).update(run_requested_at=None)
