import hashlib
import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from panel.models import InventoryDevice


class Command(BaseCommand):
    help = 'Cria, rotaciona ou revoga o token individual de um agente de inventário.'

    def add_arguments(self, parser):
        parser.add_argument('name')
        parser.add_argument('--revoke', action='store_true')

    def handle(self, *args, **options):
        name = options['name'].strip()
        if not name or len(name) > 120 or any(ord(c) < 32 for c in name):
            raise CommandError('Identificação inválida.')
        with transaction.atomic():
            if options['revoke']:
                if not InventoryDevice.objects.filter(name=name).update(active=False):
                    raise CommandError('Dispositivo inexistente.')
                self.stdout.write('Token revogado.')
                return
            token = secrets.token_urlsafe(32)
            InventoryDevice.objects.update_or_create(name=name, defaults={'active': True, 'token_hash': hashlib.sha256(token.encode()).hexdigest()})
        self.stdout.write(token)
