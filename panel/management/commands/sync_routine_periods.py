from django.core.management.base import BaseCommand
from panel.routine_history import sync_all


class Command(BaseCommand):
    help = 'Registra períodos esperados das rotinas, mesmo sem execução ou acesso ao painel.'

    def handle(self, *args, **options):
        sync_all()
        self.stdout.write('Histórico de períodos das rotinas atualizado.')
