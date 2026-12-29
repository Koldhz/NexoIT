"""PC component catalogue and conservative suggestions for legacy descriptions."""
import json
from pathlib import Path
import re
from django.core.exceptions import ValidationError

MAX_COMPONENTS = 24
# Snapshot of processor references, grouped by the families shown in the editor.
MODEL_SUGGESTIONS = json.loads(Path(__file__).with_name('processor_models.json').read_text(encoding='utf-8'))
CPU_CLOCKS = json.loads(Path(__file__).with_name('processor_clocks.json').read_text(encoding='utf-8'))
CATALOG = {
    'cpu': ('Processador', [*MODEL_SUGGESTIONS, 'Outro']),
    'ram': ('Memória RAM', ['DDR1', 'DDR2', 'DDR3', 'DDR4', 'DDR5', 'SDRAM', 'LPDDR3', 'LPDDR4', 'LPDDR5', 'Outro']),
    'storage': ('Armazenamento', ['SSD SATA', 'SSD NVMe', 'SSD SAS', 'SSD', 'HD SATA', 'HD SAS', 'HD IDE', 'eMMC', 'Outro']),
    'gpu': ('Placa de vídeo', ['Integrada', 'NVIDIA GeForce', 'NVIDIA Quadro / RTX profissional', 'AMD Radeon', 'Intel Arc', 'Outra']),
    'motherboard': ('Placa-mãe', []),
    'psu': ('Fonte', []),
    'case': ('Gabinete', []),
    'cooler': ('Refrigeração', []),
    'monitor': ('Monitor', []),
    'keyboard': ('Teclado', []),
    'mouse': ('Mouse', []),
    'other': ('Outro componente', []),
}
MONITOR_RESOLUTIONS = [('', 'Não se aplica'), ('1366x768', 'HD • 1366 × 768'), ('1600x900', 'HD+ • 1600 × 900'), ('1920x1080', 'Full HD • 1920 × 1080'), ('1920x1200', 'WUXGA • 1920 × 1200'), ('2560x1080', 'Ultrawide • 2560 × 1080'), ('2560x1440', 'QHD • 2560 × 1440'), ('3440x1440', 'Ultrawide • 3440 × 1440'), ('3840x2160', '4K • 3840 × 2160'), ('other', 'Outra (descreva no modelo)')]
CAPACITIES = ['1 GB', '2 GB', '4 GB', '8 GB', '16 GB', '32 GB', '64 GB', '128 GB', '240 GB', '256 GB', '480 GB', '512 GB', '1 TB', '2 TB', '4 TB']


def validate_components(value):
    if not isinstance(value, list) or len(value) > MAX_COMPONENTS:
        raise ValidationError(f'Cadastre no máximo {MAX_COMPONENTS} componentes por PC.')
    for index, row in enumerate(value, 1):
        error = f'Componente {index}: '
        if not isinstance(row, dict) or set(row) - {'resolution'} != {'type', 'family', 'model', 'capacity', 'quantity'}:
            raise ValidationError(error + 'estrutura inválida.')
        if not isinstance(row['type'], str) or row['type'] not in CATALOG:
            raise ValidationError(error + 'selecione o tipo da peça.')
        resolution = row.get('resolution', '')
        if not isinstance(resolution, str) or (resolution and (
                row['type'] != 'monitor' or resolution not in dict(MONITOR_RESOLUTIONS))):
            raise ValidationError(error + 'selecione uma resolução disponível para o monitor.')
        if any(not isinstance(row[key], str) or len(row[key]) > (4000 if key == 'model' else 120) for key in ['family', 'model', 'capacity']):
            raise ValidationError(error + 'use até 4.000 caracteres no modelo e 120 nos demais campos.')
        families = CATALOG[row['type']][1]
        if row['family'] and row['family'] not in families:
            raise ValidationError(error + 'a família/tecnologia não corresponde ao tipo selecionado.')
        if row['type'] in ('cpu', 'ram', 'storage', 'gpu') and not row['family']:
            raise ValidationError(error + 'selecione a família/tecnologia.')
        if row['type'] in ('ram', 'storage') and not row['capacity'].strip():
            raise ValidationError(error + 'informe a capacidade por unidade.')
        if row['type'] not in ('ram', 'storage', 'gpu') and not row['model'].strip():
            raise ValidationError(error + 'informe o modelo ou a descrição.')
        if type(row['quantity']) is not int or not 1 <= row['quantity'] <= 128:
            raise ValidationError(error + 'a quantidade deve ser de 1 a 128.')


def _cpu_text(model):
    text = re.sub(r'\((?:r|tm)\)|[®™]', '', model, flags=re.I)
    return ' '.join(re.sub(r'[‐‑–—]', '-', text).casefold().split())


def cpu_model_key(model):
    text = re.sub(r'^(?:intel|amd)\s+', '', _cpu_text(model))
    text = re.sub(r'^core\s+(?=i[3579]\b)', '', text)
    text = re.sub(r'\s+(?:cpu|processor)\b(?:\s*@.*)?$|\s*@.*$', '', text)
    return re.sub(r'^(i[3579])\s+(?=\d)', r'\1-', text)


def cpu_clock_label(model):
    base, boost = CPU_CLOCKS.get(cpu_model_key(model), (None, None))
    labels = []
    if base:
        labels.append(f'{base:g} GHz base')
    if boost and boost != base:
        labels.append(f'até {boost:g} GHz')
    if not labels:
        explicit = re.search(r'@\s*(\d+(?:[.,]\d+)?)\s*GHz\b', model, re.I)
        if explicit:
            labels.append(explicit[1] + ' GHz informado')
    return ' · '.join(labels).replace('.', ',')


CPU_FAMILY_LABELS = {
    family: re.compile(r'(?<!\w)' + re.escape(_cpu_text(family.split(' ', 1)[1])) + r'(?!\w)')
    for family in MODEL_SUGGESTIONS
}
CPU_MODEL_FAMILIES = {}
for _family, _models in MODEL_SUGGESTIONS.items():
    for _model in _models:
        CPU_MODEL_FAMILIES.setdefault(_cpu_text(_model), set()).add(_family)


def cpu_family_from_model(model):
    """Return a family only if the description identifies a single catalog family."""
    if not isinstance(model, str) or not model.strip() or len(model) > 4000:
        return None
    text = _cpu_text(model)
    vendors = set(re.findall(r'\b(?:intel|amd)\b', text))
    if len(vendors) > 1:
        return None
    matches = {family for family, pattern in CPU_FAMILY_LABELS.items() if pattern.search(text)}
    matches.update('Intel Core ' + tier for tier in re.findall(r'\bi[3579]\b', text))
    model_key = re.sub(r'^(?:intel|amd)\s+', '', text)
    matches.update(CPU_MODEL_FAMILIES.get(model_key, ()))
    if len(matches) == 1:
        family = next(iter(matches))
        if not vendors or family.split(' ', 1)[0].casefold() in vendors:
            return family
    return None


def _memory_family(text):
    families = {
        technology.upper() + generation
        for technology, generation in re.findall(
            r'(?:^|[^a-z]|gb|mb|ram)((?:lp)?ddr)[\s-]*([1-5])[lx]?(?![a-z0-9])', text)
    }
    families.update('DDR' + generation for generation in re.findall(r'\bpc([2-5])[lx]?[-\s]+\d', text))
    if not families and re.search(r'\bsdram\b', text):
        families.add('SDRAM')
    if len(families) == 1:
        family = families.pop()
        if family in CATALOG['ram'][1]:
            return family
    return None


def _ssd_family(text):
    text = re.sub(r'(?<=\d)(gb|tb)(?=[a-z])', r' \1 ', text)
    if re.search(r'(?<![a-z])hdd?(?![a-z])|\bdisco r[ií]gido\b', text):
        return None
    is_ssd = re.search(r'(?<![a-z])ssd(?![a-z])|\bsolid[\s-]+state\b', text)
    interfaces = set()
    if re.search(r'\bnvme\b', text):
        interfaces.add('NVMe')
    if re.search(r'\bsata(?:[ -]?(?:iii|ii|i|[123]))?\b', text):
        interfaces.add('SATA')
    if re.search(r'\bsas\b', text):
        interfaces.add('SAS')
    if len(interfaces) > 1 or (not is_ssd and 'NVMe' not in interfaces):
        return None
    return 'SSD ' + interfaces.pop() if interfaces else 'SSD'


def component_family_from_model(kind, model):
    if kind == 'cpu':
        return cpu_family_from_model(model)
    if not isinstance(model, str) or not model.strip() or len(model) > 4000:
        return None
    text = _cpu_text(model)
    if kind == 'ram':
        return _memory_family(text)
    if kind == 'storage':
        return _ssd_family(text)
    return None


def infer_component_family(row):
    if not isinstance(row, dict):
        return row
    kind, current = row.get('type'), row.get('family')
    if current in ('', 'Outro') or (kind == 'storage' and current == 'SSD'):
        family = component_family_from_model(kind, row.get('model'))
        if family and family != current:
            return {**row, 'family': family}
    return row


def legacy_suggestions(text):
    """Recognize whole lines; keep every unmatched line as an explicit other part."""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        row = {'type': '', 'family': '', 'model': '', 'capacity': '', 'quantity': 1}
        cpu = re.fullmatch(r'(?:Processador:\s*)?(?:Intel\s+)?(?:Core\s+)?(i[3579])[-\s]+(\d{4,5}[A-Za-z]{0,3})', line, re.I)
        ram = re.fullmatch(r'(?:Memória:\s*)?(?:(\d+)\s*[x×]\s*)?(\d+)\s*GB\s*(?:RAM\s*)?(DDR[1-5])', line, re.I)
        storage = re.fullmatch(r'(?:Armazenamento:\s*)?(SSD SATA|SSD NVMe|HD SATA|HD SAS|HD IDE)\s*(\d+)\s*(GB|TB)', line, re.I)
        if cpu:
            family, model = cpu.groups()
            row.update(type='cpu', family='Intel Core ' + family.lower(), model=family.lower() + '-' + model.upper())
        elif ram and 1 <= int(ram[1] or 1) <= 128:
            row.update(type='ram', family=ram[3].upper(), capacity=ram[2] + ' GB', quantity=int(ram[1] or 1))
        elif storage:
            family = next(x for x in CATALOG['storage'][1] if x.lower() == storage[1].lower())
            row.update(type='storage', family=family, capacity=storage[2] + ' ' + storage[3].upper())
        else:
            family = cpu_family_from_model(line)
            row.update(type='cpu' if family else 'other', family=family or '', model=line)
        rows.append(row)
    if len(rows) > MAX_COMPONENTS:
        # Keep excess source lines together, rather than truncating their content.
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        rows = rows[:MAX_COMPONENTS - 1] + [dict(type='other', family='', capacity='', quantity=1,
            model='\n'.join(lines[MAX_COMPONENTS - 1:]))]
    return rows
