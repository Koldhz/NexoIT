"""Versioned inventory schema. Keep legacy agents working and reject unsolicited fields."""
MAX_BODY = 65536
TEXT_FIELDS = {'hostname':120,'os':160,'cpu':160,'model':160,'architecture':32}
NUMBER_FIELDS = {'ram_bytes','disk_bytes'}
EXTRA_TEXT = {key:160 for key in ('manufacturer','serial_number','asset_tag','computer_type','os_version','bios_version','motherboard','agent_version')}
EXTRA_NUM = {'cpu_cores','cpu_threads','cpu_mhz'}
COLLECTIONS = {
    'ram_modules': ({'manufacturer','model','technology','slot'}, {'capacity_bytes','speed_mhz'}),
    'disks': ({'model','serial_number','technology','interface'}, {'capacity_bytes'}),
    'gpus': ({'model','driver'}, set()),
    'monitors': ({'model','manufacturer','serial_number','resolution'}, set()),
}


def text_ok(value, limit=160):
    return isinstance(value,str) and len(value)<=limit and not any(ord(c)<32 for c in value)


def number_ok(value, limit=2**60):
    return type(value) is int and 0<=value<=limit


def validate_report(data):
    if not isinstance(data,dict):
        raise ValueError('Invalid report')
    base=set(TEXT_FIELDS)|NUMBER_FIELDS
    extra=set(EXTRA_TEXT)|EXTRA_NUM|set(COLLECTIONS)|{'schema_version'}
    if not base<=set(data) or set(data)-base-extra:
        raise ValueError('Invalid fields')
    if set(data)-base and (type(data.get('schema_version')) is not int or data['schema_version']!=2):
        raise ValueError('Invalid schema')
    for field,limit in {**TEXT_FIELDS,**EXTRA_TEXT}.items():
        if field in data and not text_ok(data[field],limit):
            raise ValueError('Invalid text')
    if not data['hostname']:
        raise ValueError('Missing hostname')
    for field in NUMBER_FIELDS|EXTRA_NUM:
        if field in data and not number_ok(data[field], 1000000 if field in EXTRA_NUM else 2**60):
            raise ValueError('Invalid number')
    for group,(strings,numbers) in COLLECTIONS.items():
        if group not in data: continue
        rows=data[group]
        if not isinstance(rows,list) or len(rows)>24: raise ValueError('Invalid collection')
        for row in rows:
            if not isinstance(row,dict) or not row or set(row)-strings-numbers: raise ValueError('Invalid component')
            if any(not text_ok(row[k]) for k in strings & set(row)): raise ValueError('Invalid component text')
            if any(not number_ok(row[k], 1000000 if k=='speed_mhz' else 2**60) for k in numbers & set(row)): raise ValueError('Invalid component capacity')
    return data


def capacity(value, binary=False):
    """RAM uses binary GiB; physical manufacturer storage uses decimal GB/TB."""
    if not value or not number_ok(value): return '—'
    base=1024 if binary else 1000
    units=('B','KiB','MiB','GiB','TiB') if binary else ('B','kB','MB','GB','TB')
    amount=float(value)
    for unit in units[:-1]:
        if amount<base: break
        amount/=base
    else: unit=units[-1]
    return f'{amount:.1f}'.rstrip('0').rstrip('.').replace('.',',')+' '+unit


def display_hardware(data):
    data=data or {}
    result=dict(data)
    modules=data.get('ram_modules',[])
    disks=data.get('disks',[])
    installed=sum(row.get('capacity_bytes',0) for row in modules)
    disk_total=sum(row.get('capacity_bytes',0) for row in disks)
    result['ram_label']=capacity(installed or data.get('ram_bytes'),True)
    result['available_ram_label']=capacity(data.get('ram_bytes'),True)
    result['disk_label']=capacity(disk_total or data.get('disk_bytes'),False)
    result['volume_label']=capacity(data.get('disk_bytes'),False)
    result['disk_source']='Discos físicos' if disk_total else 'Volume do sistema'
    result['ram_source']='RAM instalada' if installed else 'RAM utilizável'
    result['ram_modules']=[dict(row,capacity_label=capacity(row.get('capacity_bytes'),True)) for row in modules]
    result['disks']=[dict(row,capacity_label=capacity(row.get('capacity_bytes'))) for row in disks]
    return result
