import pymysql
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from panel.models import KnowledgeArticle, SyncState
from panel.osticket import connect, table_prefix, local_datetime, article_text

class Command(BaseCommand):
    help = 'Importa artigos públicos, internos e destacados do osTicket 1.18.'

    def handle(self, *args, **options):
        if not settings.OSTICKET_HOST:
            self.stdout.write('osTicket não configurado; base de conhecimento ignorada.')
            return
        SyncState.objects.update_or_create(key='knowledge', defaults={'last_attempt': timezone.now()})
        connection = None
        try:
            prefix = table_prefix()
            connection = connect()
            with connection.cursor() as cursor:
                cursor.execute(f'''SELECT f.faq_id, f.question, f.answer, f.updated, f.created,
                    c.name AS category, c.ispublic, f.ispublished
                    FROM `{prefix}faq` f
                    JOIN `{prefix}faq_category` c ON c.category_id = f.category_id
                    WHERE f.ispublished IN (0, 1, 2)''')
                rows = cursor.fetchall()
            with transaction.atomic():
                ids = []
                for row in rows:
                    ids.append(row['faq_id'])
                    KnowledgeArticle.objects.update_or_create(external_id=row['faq_id'], defaults={'title': row['question'], 'body': article_text(row['answer'] or ''), 'category': row['category'], 'public': bool(row['ispublic']) and row['ispublished'] != 0, 'updated_at': local_datetime(row['updated'] or row['created'])})
                KnowledgeArticle.objects.exclude(external_id__in=ids).delete()
                SyncState.objects.update_or_create(key='knowledge', defaults={'last_success': timezone.now(), 'error': ''})
            self.stdout.write(f'{len(rows)} artigos sincronizados.')
        except (pymysql.MySQLError, ValueError, TypeError, KeyError) as exc:
            SyncState.objects.update_or_create(key='knowledge', defaults={'error': 'Falha ao importar artigos. Verifique conexão, permissões e esquema do osTicket.'})
            raise CommandError(f'Importação de artigos falhou ({type(exc).__name__}); cache anterior preservado.') from None
        finally:
            if connection:
                connection.close()
