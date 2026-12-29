"""Recover an encrypted snapshot to a NEW file, without touching the live database."""
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from cryptography.fernet import InvalidToken
from panel.connector_config import encryption

class Command(BaseCommand):
    help = 'Descriptografa uma cópia NexoIT usando a chave original da instalação.'
    def add_arguments(self, parser):
        parser.add_argument('source')
        parser.add_argument('output')
    def handle(self, *args, **options):
        source, output = Path(options['source']), Path(options['output'])
        try:
            data = encryption('snapshot export').decrypt(source.read_bytes())
            with output.open('xb') as file:
                file.write(data)
        except (OSError, InvalidToken):
            raise CommandError('Não foi possível recuperar a cópia. Confira a chave, origem e destino novo.') from None
        self.stdout.write('Cópia recuperada. O banco em uso não foi alterado.')
