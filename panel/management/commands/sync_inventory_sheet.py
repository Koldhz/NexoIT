from django.core.management.base import BaseCommand, CommandError
from panel.inventory_sharepoint import (configured, flow, import_inventory, export_inventory, link_inventory_row, SheetError)
from panel.models import InventorySheetState
import json


class Command(BaseCommand):
    help = 'Importa o inventário do SharePoint em prévia ou sincroniza alterações do painel.'

    def add_arguments(self, parser):
        parser.add_argument('--initial', action='store_true')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--status', action='store_true')
        reconcile = parser.add_mutually_exclusive_group()
        reconcile.add_argument('--link', type=int, metavar='PC_ID')
        reconcile.add_argument('--new-for', type=int, metavar='PESSOA_ID',
                               help='Cria um PC a partir de uma linha conferida e o vincula ao colaborador.')
        parser.add_argument('--row', type=int)
        parser.add_argument('--prefer-panel', action='store_true',
                            help='Ao vincular, envia as diferenças para a planilha no próximo ciclo.')

    def handle(self, *args, **options):
        if options['status']:
            state = InventorySheetState.objects.filter(pk=1).first()
            self.stdout.write(json.dumps({'initialized': bool(state and state.initialized),
                'last_success': str(state.last_success) if state and state.last_success else None,
                'report': state.report if state else []}, ensure_ascii=False))
            return
        reconcile = options['link'] is not None or options['new_for'] is not None
        if options['initial'] and reconcile:
            raise CommandError('Use apenas um entre --initial, --link e --new-for.')
        if options['apply'] and not (options['initial'] or reconcile):
            raise CommandError('--apply exige --initial, --link ou --new-for.')
        if reconcile != (options['row'] is not None):
            raise CommandError('--row exige --link ou --new-for e vice-versa.')
        if options['prefer_panel'] and not reconcile:
            raise CommandError('--prefer-panel exige --link ou --new-for.')
        if not configured():
            if options['initial'] or reconcile:
                raise CommandError('Configure a fila SharePoint antes de importar ou vincular.')
            return
        try:
            if options['initial']:
                report = import_inventory(flow('read'), apply=options['apply'])
                self.stdout.write(json.dumps(report, ensure_ascii=False))
            elif reconcile:
                report = link_inventory_row(flow('read'), options['link'], options['row'],
                                            apply=options['apply'], prefer_panel=options['prefer_panel'],
                                            person_id=options['new_for'])
                self.stdout.write(json.dumps(report, ensure_ascii=False))
            else:
                export_inventory()
        except SheetError as exc:
            if not options['initial'] and not reconcile:
                state = InventorySheetState.objects.filter(pk=1, initialized=True).first()
                if state:
                    state.report = [entry for entry in state.report if entry.get('phase') != 'connection'] + [
                        {'status': 'revisar', 'phase': 'connection', 'reason': 'Falha de comunicação com o SharePoint'}]
                    state.save(update_fields=['report'])
            raise CommandError(str(exc)) from None
