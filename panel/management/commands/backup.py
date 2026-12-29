import sqlite3
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

class Command(BaseCommand):
    help = 'Cria snapshot consistente do SQLite, mesmo com o painel em uso.'

    def add_arguments(self, parser):
        parser.add_argument('--output', default='')

    def handle(self, *args, **options):
        directory = settings.DATA_DIR / 'backups'
        directory.mkdir(exist_ok=True)
        target = Path(options['output']) if options['output'] else directory / f'panel-{timezone.now():%Y%m%d-%H%M%S-%f}.sqlite3'
        if target.exists():
            raise CommandError('Destino já existe; backup não sobrescreve arquivos.')
        source = Path(settings.DATABASES['default']['NAME'])
        if not source.exists():
            raise CommandError('Banco de origem não encontrado.')
        with sqlite3.connect(f'{source.as_uri()}?mode=ro', uri=True) as origin, sqlite3.connect(target) as destination:
            origin.backup(destination)
        self.stdout.write(f'Backup criado: {target}')
