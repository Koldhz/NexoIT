"""Inventory synchronization through a narrowly scoped Office Script flow."""
import json
import os
import re
import unicodedata
from urllib.parse import urlsplit, urlencode
from uuid import UUID
from urllib.request import Request, build_opener, HTTPRedirectHandler

from django.db import transaction
from django.conf import settings
from django.utils import timezone
from .models import Equipment, EquipmentMovement, InventorySheetBinding, InventorySheetState, Person
from .pc_components import component_family_from_model, infer_component_family

FIELDS = ('usuario', 'hostname', 'modelo', 'processador', 'ram', 'armazenamento', 'monitor', 'patrimonio', 'so')
PARTS = {3: 'cpu', 4: 'ram', 5: 'storage', 6: 'monitor'}
MAX_ROWS = 5000


class SheetError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def configured():
    return not settings.LOCAL_TEST_MODE and bool(os.getenv('INVENTORY_QUEUE_LIST_ID') or os.getenv('INVENTORY_FLOW_URL'))


def flow(operation, changes=None):
    if settings.LOCAL_TEST_MODE:
        raise SheetError('Integração externa desativada no teste local.')
    if os.getenv('INVENTORY_QUEUE_LIST_ID'):
        from .inventory_graph_queue import queue_flow, QueueError
        try:
            return queue_flow(operation, changes)
        except QueueError as exc:
            raise SheetError(str(exc)) from None
    url = os.environ.get('INVENTORY_FLOW_URL', '')
    target = urlsplit(url)
    host = target.hostname or ''
    if (target.scheme != 'https' or target.username or target.password or target.port not in (None, 443)
            or not host.endswith(('.logic.azure.com', '.api.powerplatform.com'))):
        raise SheetError('Configure uma URL HTTPS oficial do Power Automate.')
    body = json.dumps({'operation': operation, 'changes': changes or []}, ensure_ascii=False).encode()
    try:
        tenant = str(UUID(os.environ['INVENTORY_TENANT_ID']))
        client = str(UUID(os.environ['INVENTORY_CLIENT_ID']))
        secret = os.environ['INVENTORY_CLIENT_SECRET']
        if not secret:
            raise ValueError()
        token_url = f'https://login.microsoftonline.com/{tenant}/oauth2/token'
        token_body = urlencode({'grant_type': 'client_credentials', 'client_id': client,
                                'client_secret': secret, 'resource': 'https://service.flow.microsoft.com/'}).encode()
        opener = build_opener(NoRedirect())
        with opener.open(Request(token_url, data=token_body, method='POST'), timeout=20) as response:
            token = json.loads(response.read(100_001))['access_token']
        if not isinstance(token, str) or len(token) > 100_000:
            raise ValueError()
        request = Request(url, data=body, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token}, method='POST')
        with build_opener(NoRedirect()).open(request, timeout=60) as response:
            payload = response.read(8_000_001)
        if len(payload) > 8_000_000:
            raise ValueError()
        result = json.loads(payload)
        if isinstance(result, str):
            result = json.loads(result)
        if not isinstance(result, dict) or result.get('ok') is not True:
            raise ValueError()
        return result
    except Exception:
        # Do not leak the signed flow URL, credentials or spreadsheet data in worker logs.
        raise SheetError('Falha na comunicação com a planilha; confira o fluxo e tente novamente.') from None


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def validate_values(values):
    if not isinstance(values, list) or len(values) != len(FIELDS):
        raise SheetError('Estrutura de linha inválida.')
    if any(not isinstance(value, str) or len(value) > 4000 for value in values):
        raise SheetError('Conteúdo de célula inválido ou muito longo.')
    return values


def source_rows(result):
    rows = result.get('rows')
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise SheetError('Quantidade de linhas inválida.')
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or type(row.get('row')) is not int or not 5 <= row['row'] <= 1000000 or row['row'] in seen:
            raise SheetError('Identificador de linha inválido.')
        panel_id = row.get('panelId', '')
        if not isinstance(panel_id, str) or (panel_id and not re.fullmatch(r'PC-[1-9][0-9]*', panel_id)):
            raise SheetError('Identificador de equipamento inválido.')
        seen.add(row['row'])
        yield row['row'], validate_values(row.get('values'))


def render_component(part):
    family, model, capacity = (part[key] for key in ('family', 'model', 'capacity'))
    described_family = component_family_from_model(part['type'], model)
    if (family == 'Outro' or family == described_family) and capacity in ('', 'Não discriminada') and model:
        detail = model
    else:
        detail = ' '.join(value for value in (family, model, capacity) if value)
    return (str(part['quantity']) + 'x ' if part['quantity'] > 1 else '') + detail


def panel_values(eq):
    values = [eq.person.name if eq.person_id else eq.get_state_display(), eq.hostname, eq.description,
              '', '', '', '', eq.asset_tag, eq.operating_system]
    for index, kind in PARTS.items():
        values[index] = ' | '.join(render_component(part) for part in eq.components if part['type'] == kind)
    return values


def parse_parts(index, raw):
    if not raw.strip():
        return []
    kind = PARTS[index]
    # Preserve unstructured source text without guessing per-stick/drive capacity.
    pieces = re.split(r'\s*\|\s*|\r?\n', raw) if kind == 'monitor' else [raw]
    return [infer_component_family(dict(type=kind, family='' if kind == 'monitor' else 'Outro', model=part.strip(),
                 capacity='Não discriminada' if kind in ('ram', 'storage') else '', quantity=1))
            for part in pieces if part.strip()]


def match_existing(values, pcs, people):
    name, hostname, _, _, _, _, _, asset, _ = values
    n, h, a = map(normalized, (name, hostname, asset))
    matches = [eq for eq in pcs if (h and normalized(eq.hostname) == h) or (a and normalized(eq.asset_tag) == a)]
    if len(matches) > 1:
        return None, None, 'identificadores correspondem a PCs diferentes'
    exact = [p for p in people if normalized(p.name) == n]
    if len(exact) > 1:
        return None, None, 'mais de um colaborador com o mesmo nome'
    person = exact[0] if exact else None
    if matches:
        eq = matches[0]
        if (not person or eq.person_id != person.pk) or (h and eq.hostname and normalized(eq.hostname) != h) or (a and eq.asset_tag and normalized(eq.asset_tag) != a):
            return None, None, 'identidade do PC ou colaborador divergente'
        return eq, person, ''
    if person:
        candidates = [eq for eq in pcs if eq.person_id == person.pk]
        if len(candidates) > 1:
            return None, None, 'colaborador possui vários PCs sem identificação conclusiva'
        if candidates:
            eq = candidates[0]
            if (h and eq.hostname and normalized(eq.hostname) != h) or (a and eq.asset_tag and normalized(eq.asset_tag) != a):
                return None, None, 'hostname ou patrimônio divergente'
            return eq, person, ''
    elif n and any(normalized(p.name).startswith(n + ' ') or n.startswith(normalized(p.name) + ' ') for p in people):
        return None, None, 'nome semelhante; confirmar colaborador antes de importar'
    return None, person, ''


def merge_sheet_equipment(eq, values):
    new = eq.pk is None
    before = panel_values(eq)
    divergences = []
    for index, field in ((1, 'hostname'), (2, 'description'), (7, 'asset_tag'), (8, 'operating_system')):
        if values[index].strip() and (not getattr(eq, field) or new):
            setattr(eq, field, values[index].strip())
        elif values[index].strip() and normalized(before[index]) != normalized(values[index]):
            divergences.append(FIELDS[index])
    for index, kind in PARTS.items():
        if not values[index].strip():
            continue
        if not any(part['type'] == kind for part in eq.components):
            parts = parse_parts(index, values[index])
            if len(eq.components) + len(parts) <= 24:
                eq.components = [*eq.components, *parts]
            else:
                divergences.append(FIELDS[index])
        elif normalized(before[index]) != normalized(values[index]):
            divergences.append(FIELDS[index])
    return divergences


def invalid_equipment_row(values):
    return (not values[0].strip()
            or any(len(values[index]) > limit for index, limit in ((0, 120), (1, 120), (2, 160), (7, 100), (8, 160)))
            or any(re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', value) for value in values)
            or any(separator in values[1] for separator in ('/', '|', '\n', '\r')))


@transaction.atomic
def import_inventory(result, apply=False):
    state, _ = InventorySheetState.objects.get_or_create(pk=1)
    if state.initialized:
        raise SheetError('Importação inicial já realizada.')
    rows = list(source_rows(result))
    if not rows:
        raise SheetError('A planilha não retornou registros.')
    pcs = list(Equipment.objects.filter(kind='pc').select_related('person'))
    people = list(Person.objects.all())
    report = []
    names = {}
    keys = {}
    for rownum, values in rows:
        for index in (1, 7):
            key = normalized(values[index])
            if key:
                keys.setdefault((index, key), []).append(rownum)
        if values[0].strip():
            names.setdefault(normalized(values[0]), []).append(rownum)
    original_ids = {eq.pk for eq in pcs}
    for rownum, v in rows:
        if not any(value.strip() for value in v):
            continue
        note = {'row': rownum}
        if (invalid_equipment_row(v)
                or any(len(keys.get((i, normalized(v[i])), [])) > 1 for i in (1, 7) if v[i].strip())):
            report.append({**note, 'status': 'revisar', 'reason': 'identidade ausente, múltipla, repetida ou fora do limite'})
            continue
        eq, person, error = match_existing(v, pcs, people)
        if not error and len(names.get(normalized(v[0]), [])) > 1 and (not eq or not ((v[1] and eq.hostname and normalized(v[1]) == normalized(eq.hostname)) or (v[7] and eq.asset_tag and normalized(v[7]) == normalized(eq.asset_tag)))):
            error = 'várias linhas para o mesmo colaborador sem correspondência exata'
        if error or (eq and InventorySheetBinding.objects.filter(equipment=eq).exists()):
            report.append({**note, 'status': 'revisar', 'reason': error or 'PC já vinculado a outra linha'})
            continue
        if not person:
            person = Person.objects.create(name=v[0].strip())
            people.append(person)
        if not eq:
            eq = Equipment(person=person, kind='pc', state='assigned', description=v[2].strip() or 'PC sem modelo informado')
            created = True
        else:
            created = False
        divergences = merge_sheet_equipment(eq, v)
        eq.full_clean()
        eq.save()
        if created:
            pcs.append(eq)
            record_sheet_import(eq)
        InventorySheetBinding.objects.create(equipment=eq, source=v, local_values=panel_values(eq))
        report.append({**note, 'status': 'divergencia' if divergences else 'importado', 'fields': divergences})
    # Existing unmatched PCs are held for review, never blindly appended to the existing workbook.
    for eq in Equipment.objects.filter(pk__in=original_ids, sheet_binding__isnull=True):
        InventorySheetBinding.objects.create(equipment=eq, blocked=True)
        report.append({'equipment': eq.pk, 'status': 'revisar', 'reason': 'PC existente sem correspondência confirmada'})
    state.initialized = True
    state.last_success = timezone.now()
    state.report = report
    state.save()
    if not apply:
        transaction.set_rollback(True)
    return report


def export_inventory():
    state = InventorySheetState.objects.filter(pk=1, initialized=True).first()
    if not state:
        return
    # Snapshot the values before contacting the flow. Changes during this request get picked up next cycle.
    changes, captured = [], {}
    bindings = {b.equipment_id: b for b in InventorySheetBinding.objects.exclude(equipment=None)}
    for eq in Equipment.objects.filter(kind='pc').select_related('person'):
        binding = bindings.get(eq.pk)
        if binding and binding.blocked:
            continue
        current = panel_values(eq)
        if binding:
            old = binding.local_values
            if len(old) != len(FIELDS) or len(binding.source) != len(FIELDS):
                continue
            # Only overwrite changed panel fields; untouched initial divergences remain visible for review.
            target = [current[i] if current[i] != old[i] else binding.source[i] for i in range(len(FIELDS))]
            if target == binding.source:
                continue
            expected = binding.source
        else:
            if eq.state != 'assigned':
                continue
            expected, target = [], current
        validate_values(target)
        changes.append({'id': eq.pk, 'expected': expected, 'target': target})
        captured[eq.pk] = current
        if len(changes) == 100:
            break
    if not changes:
        return
    result = flow('apply', changes)
    results = result.get('results')
    if not isinstance(results, list) or len(results) != len(changes):
        raise SheetError('Resposta incompleta da sincronização.')
    change_map = {c['id']: c for c in changes}
    seen = set()
    for item in results:
        if not isinstance(item, dict) or type(item.get('id')) is not int or item['id'] not in change_map or item['id'] in seen or item.get('status') not in ('ok', 'conflict'):
            raise SheetError('Resposta inválida da sincronização.')
        seen.add(item['id'])
    with transaction.atomic():
        # The worker is single-instance; use a DB transaction for the acknowledgement.
        issues = []
        for item in results:
            pk = item['id']
            if item['status'] != 'ok':
                issues.append({'equipment': pk, 'status': 'revisar', 'reason': 'linha alterada, ambígua ou não localizada no SharePoint'})
                continue
            if Equipment.objects.filter(pk=pk).exists():
                InventorySheetBinding.objects.update_or_create(equipment_id=pk, defaults={
                    'source': change_map[pk]['target'], 'local_values': captured[pk], 'blocked': False})
        original = [entry for entry in state.report if entry.get('phase') not in ('export', 'connection')]
        state.report = original + [{**entry, 'phase': 'export'} for entry in issues]
        if not issues:
            state.last_success = timezone.now()
        state.save(update_fields=['report', 'last_success'])


def record_sheet_import(eq):
    EquipmentMovement.objects.create(
        equipment=eq, description=eq.description, quantity=1, origin='SharePoint',
        destination=eq.location, note='Importação do inventário',
    )


@transaction.atomic
def link_inventory_row(result, equipment_id, row_number, apply=False, prefer_panel=False, person_id=None):
    """Explicit operator reconciliation; does not write to the workbook."""
    state = InventorySheetState.objects.select_for_update().filter(pk=1, initialized=True).first()
    if not state:
        raise SheetError('Faça primeiro a importação inicial.')
    rows = dict(source_rows(result))
    values = rows.get(row_number)
    if values is None or not any(value.strip() for value in values):
        raise SheetError('Linha de equipamento não encontrada.')
    sheet_id = next(row.get('panelId') for row in result['rows'] if row['row'] == row_number)
    if sheet_id and (not equipment_id or sheet_id != f'PC-{equipment_id}'):
        raise SheetError('A linha contém o identificador de outro equipamento.')
    bindings = InventorySheetBinding.objects.all()
    if equipment_id is not None:
        bindings = bindings.exclude(equipment_id=equipment_id)
    if any(binding.source == values for binding in bindings):
        raise SheetError('A linha já foi vinculada a outro PC.')
    if list(rows.values()).count(values) > 1 and not sheet_id:
        raise SheetError('A linha é idêntica a outra linha sem identificação exclusiva.')
    if person_id is not None:
        person = Person.objects.filter(pk=person_id).first()
        if not person or invalid_equipment_row(values):
            raise SheetError('Colaborador ou dados da linha inválidos.')
        identities = [(field, normalized(values[index])) for index, field in ((1, 'hostname'), (7, 'asset_tag'))]
        for field, identity in identities:
            if identity and any(normalized(value) == identity for value in Equipment.objects.filter(kind='pc')
                                .exclude(**{field: ''}).values_list(field, flat=True)):
                raise SheetError('Já existe um PC com o hostname ou patrimônio da linha. Vincule o PC existente.')
        eq = Equipment(person=person, kind='pc', state='assigned', description='PC sem modelo informado')
        merge_sheet_equipment(eq, values)
        eq.full_clean()
    else:
        eq = Equipment.objects.filter(pk=equipment_id, kind='pc').select_related('person').first()
        if not eq:
            raise SheetError('PC não encontrado.')
    current = panel_values(eq)
    report = {'equipment': eq.pk, 'row': row_number, 'fields': [field for i, field in enumerate(FIELDS)
               if normalized(current[i]) != normalized(values[i])]}
    if apply:
        if eq.pk is None:
            eq.save()
            record_sheet_import(eq)
            report['equipment'] = eq.pk
        baseline = [source if value else value for source, value in zip(values, current)] if prefer_panel else current
        InventorySheetBinding.objects.update_or_create(equipment=eq, defaults={
            'source': values, 'local_values': baseline, 'blocked': False})
        state.report = [entry for entry in state.report
                        if entry.get('equipment') != eq.pk and entry.get('row') != row_number]
        if report['fields']:
            state.report.append({**report, 'status': 'divergencia'})
        state.save(update_fields=['report'])
    return report
