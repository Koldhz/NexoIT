import pymysql
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from panel.models import Ticket, SyncState
from panel.osticket import connect, table_prefix, local_datetime

class Command(BaseCommand):
    help = 'Importa tickets do osTicket 1.18 via credencial MySQL somente leitura.'

    def handle(self, *args, **options):
        if not settings.OSTICKET_HOST:
            self.stdout.write('osTicket não configurado; sincronização ignorada.')
            return
        SyncState.objects.update_or_create(key='osticket', defaults={'last_attempt': timezone.now()})
        connection = None
        try:
            prefix = table_prefix()
            connection = connect()
            # Complete read snapshot: old tickets can reopen, close or disappear.
            with connection.cursor() as cursor:
                cursor.execute(f'''SELECT t.ticket_id, t.number, c.subject, u.name AS requester,
                    s.name AS status, s.state, p.priority_desc AS priority,
                    CONCAT_WS(' ', staff.firstname, staff.lastname) AS assigned_to,
                    t.created, t.updated, t.closed
                    FROM `{prefix}ticket` t
                    JOIN `{prefix}ticket_status` s ON s.id = t.status_id
                    LEFT JOIN `{prefix}ticket__cdata` c ON c.ticket_id = t.ticket_id
                    LEFT JOIN `{prefix}user` u ON u.id = t.user_id
                    LEFT JOIN `{prefix}ticket_priority` p ON p.priority_id = c.priority
                    LEFT JOIN `{prefix}staff` staff ON staff.staff_id = t.staff_id''')
                rows = cursor.fetchall()
            with transaction.atomic():
                ids = []
                for row in rows:
                    ids.append(row['ticket_id'])
                    Ticket.objects.update_or_create(external_id=row['ticket_id'], defaults={'number': str(row['number']), 'subject': row['subject'] or '(sem assunto)', 'requester': row['requester'] or '', 'status': row['status'], 'state': row['state'], 'priority': row['priority'] or '', 'assigned_to': row['assigned_to'] or '', 'created_at': local_datetime(row['created']), 'updated_at': local_datetime(row['updated'] or row['created'])})
                Ticket.objects.exclude(external_id__in=ids).delete()
                SyncState.objects.update_or_create(key='osticket', defaults={'last_success': timezone.now(), 'error': ''})
            self.stdout.write(f'{len(rows)} tickets sincronizados.')
        except (pymysql.MySQLError, ValueError) as exc:
            # Credentials and SQL are never shown in the UI or logs.
            SyncState.objects.update_or_create(key='osticket', defaults={'error': 'Falha ao sincronizar. Verifique conexão, permissões e compatibilidade do esquema.'})
            raise CommandError(f'Sincronização falhou ({type(exc).__name__}); cache anterior preservado.') from None
        finally:
            if connection:
                connection.close()
