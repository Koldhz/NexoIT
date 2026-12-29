"""Interface estreita do executor host. Não é um endpoint de rede."""
import re
import sys
from django.core.management.base import BaseCommand, CommandError
from panel import restore_queue


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('action', choices=['poll','export-key','export-backup','success','failed'])
        parser.add_argument('job_id', nargs='?', default='')

    def handle(self, *args, **options):
        action, job_id = options['action'], options['job_id']
        if action == 'poll':
            self.stdout.write(restore_queue.claim())
            return
        if not re.fullmatch(r'[0-9a-f]{32}', job_id):
            raise CommandError('Identificador inválido.')
        try:
            if action.startswith('export-'):
                sys.stdout.buffer.write(restore_queue.export(job_id, action.split('-',1)[1]))
            else:
                restore_queue.finish(job_id, action)
        except Exception:
            raise CommandError('Operação da restauração indisponível.') from None
