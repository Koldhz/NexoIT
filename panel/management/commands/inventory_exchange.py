"""Explicit, non-destructive JSON interchange for unassigned stock assets."""
import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from panel.models import AuditEvent, Equipment


FIELDS = ('kind', 'description', 'quantity', 'asset_tag', 'hostname', 'serial_number', 'operating_system', 'computer_type')
MAX_BYTES = 2 * 1024 * 1024
MAX_RECORDS = 1000


class Command(BaseCommand):
    help = 'Exporta estoque não atribuído ou importa novos registros JSON. Importação exige --apply.'

    def add_arguments(self, parser):
        parser.add_argument('operation', choices=['export', 'import'])
        parser.add_argument('file', type=Path)
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **opts):
        path = opts['file']
        if opts['operation'] == 'export':
            rows = list(Equipment.objects.filter(state='stock').order_by('pk').values(*FIELDS)[:MAX_RECORDS + 1])
            if len(rows) > MAX_RECORDS:
                raise CommandError('Exportação excede o limite de registros.')
            data = json.dumps({'schema': 1, 'assets': rows}, ensure_ascii=False, indent=2).encode('utf-8')
            if len(data) > MAX_BYTES:
                raise CommandError('Exportação excede o limite de tamanho.')
            try:
                with path.open('xb') as output:
                    output.write(data)
            except OSError as exc:
                raise CommandError('Não foi possível criar o arquivo sem sobrescrever.') from exc
            self.stdout.write(f'{len(rows)} registros exportados.')
            return
        try:
            with path.open('rb') as source:
                raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError
            data = json.loads(raw)
            if not isinstance(data, dict) or set(data) != {'schema', 'assets'} or type(data['schema']) is not int or data['schema'] != 1:
                raise ValueError
            rows = data['assets']
            if not isinstance(rows, list) or len(rows) > MAX_RECORDS:
                raise ValueError
        except (OSError, ValueError, RecursionError) as exc:
            raise CommandError('Arquivo inválido ou acima do limite.') from exc
        with transaction.atomic():
            seen = set()
            assets = []
            for index, row in enumerate(rows, start=1):
                if not isinstance(row, dict) or set(row) != set(FIELDS) or type(row['quantity']) is not int:
                    raise CommandError(f'Registro {index}: estrutura inválida.')
                if any(not isinstance(row[f], str) or any(ord(c) < 32 for c in row[f]) for f in FIELDS if f != 'quantity'):
                    raise CommandError(f'Registro {index}: texto inválido.')
                asset = Equipment(state='stock', **row)
                try:
                    asset.full_clean()
                    if not asset.description.strip() or not 1 <= asset.quantity <= 32767:
                        raise ValidationError('invalid quantity or description')
                    for key in ('asset_tag', 'serial_number', 'hostname'):
                        value = getattr(asset, key).strip()
                        marker = (key, value.casefold())
                        if value and (marker in seen or Equipment.objects.filter(**{f'{key}__iexact': value}).exists()):
                            raise ValidationError('duplicate identifier')
                        if value:
                            seen.add(marker)
                            setattr(asset, key, value)
                except ValidationError as exc:
                    raise CommandError(f'Registro {index}: campo inválido ou identificação duplicada.') from exc
                assets.append(asset)
            if opts['apply']:
                Equipment.objects.bulk_create(assets)
                AuditEvent.objects.create(action='Estoque importado', detail=f'{len(assets)} registros via JSON')
        self.stdout.write(f'{len(assets)} registros ' + ('importados.' if opts['apply'] else 'validados; nada alterado.'))
