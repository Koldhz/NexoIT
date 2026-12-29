from datetime import datetime
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from panel.integration_http import read_json
from panel.models import Ticket, SyncState


def timestamp(value):
    if not value:
        return None
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if timezone.is_naive(result):
        raise ValueError('Timestamp sem fuso')
    return result


class Command(BaseCommand):
    help = 'Importa os cálculos nativos de SLA do osTicket sem alterar chamados.'

    def handle(self, *args, **options):
        if not settings.OSTICKET_SLA_URL:
            return
        SyncState.objects.update_or_create(key='ticket-sla', defaults={'last_attempt': timezone.now()})
        try:
            payload = read_json(settings.OSTICKET_SLA_URL, settings.OSTICKET_SLA_TOKEN)
            computed_at = timestamp(payload['computed_at'])
            if abs((timezone.now() - computed_at).total_seconds()) > 180:
                raise ValueError('Cálculo desatualizado')
            updates = []
            for row in payload['tickets']:
                updates.append((int(row['id']), {'sla_name': str(row.get('sla_name') or '')[:80],
                    'sla_hours': row.get('sla_hours'), 'due_at': timestamp(row.get('due_at')),
                    'closed_at': timestamp(row.get('closed_at')), 'created_at': timestamp(row['created_at']),
                    'remaining_work_seconds': int(row['remaining_work_seconds']) if row.get('remaining_work_seconds') is not None else None,
                    'sla_computed_at': computed_at}))
            with transaction.atomic():
                ids = []
                for pk, values in updates:
                    ids.append(pk)
                    Ticket.objects.filter(external_id=pk).update(**values)
                Ticket.objects.exclude(external_id__in=ids).update(sla_computed_at=None)
                SyncState.objects.update_or_create(key='ticket-sla', defaults={'last_success': timezone.now(), 'error': ''})
            self.stdout.write(f'{len(updates)} SLAs importados do osTicket.')
        except Exception as exc:
            SyncState.objects.update_or_create(key='ticket-sla', defaults={'error': 'Não foi possível confirmar os prazos no osTicket. Cálculos anteriores preservados.'})
            raise CommandError(f'Falha ao importar SLA ({type(exc).__name__}).') from None
