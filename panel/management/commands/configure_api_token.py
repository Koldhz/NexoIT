import hashlib
import secrets
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from panel.models import IntegrationToken, AuditEvent


class Command(BaseCommand):
    help = 'Provisiona ou revoga uma credencial de integração de somente leitura (HTTPS).'

    def add_arguments(self, parser):
        parser.add_argument('name')
        parser.add_argument('--scope', action='append', choices=['read:summary', 'read:assets', 'read:devices'])
        parser.add_argument('--days', type=int, default=30)
        parser.add_argument('--revoke', action='store_true')

    def handle(self, *args, **opts):
        name = opts['name'].strip()
        if not name or len(name) > 100 or any(ord(c) < 32 for c in name):
            raise CommandError('Nome inválido.')
        with transaction.atomic():
            if opts['revoke']:
                if not IntegrationToken.objects.filter(name=name).update(active=False):
                    raise CommandError('Credencial inexistente.')
                AuditEvent.objects.create(action='Credencial API revogada', detail=name)
                self.stdout.write('Credencial revogada.')
                return
            if not opts['scope'] or not 1 <= opts['days'] <= 90:
                raise CommandError('Informe pelo menos um --scope e validade entre 1 e 90 dias.')
            token = secrets.token_urlsafe(32)
            IntegrationToken.objects.update_or_create(name=name, defaults={'digest': hashlib.sha256(token.encode()).hexdigest(), 'active': True,
                'scopes': sorted(set(opts['scope'])), 'expires_at': timezone.now()+timedelta(days=opts['days'])})
            AuditEvent.objects.create(action='Credencial API provisionada', detail=name)
        self.stdout.write(token)
