"""Narrow host request: one validated DNS name, no command or arbitrary path."""
import json
import re
import secrets
import time
from django.conf import settings
from .restore_queue import atomic_write, locked


def normalize_domain(value):
    if not isinstance(value, str):
        raise ValueError('Informe um domínio público válido.')
    name = value.strip().lower()
    labels = name.split('.')
    if len(name)>253 or len(labels)<2 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels) or not re.search(r'[a-z]',labels[-1]) or name.endswith(('.local','.internal','.localhost','.home.arpa','.test','.invalid','.example')):
        raise ValueError('Informe um domínio público, sem https://, porta ou caminho.')
    return name


def path(name):
    return settings.DATA_DIR / ('domain-'+name)


def state():
    try:
        value=json.loads(path('state.json').read_text(encoding='utf-8'))
        if not isinstance(value, dict) or not re.fullmatch(r'[0-9a-f]{32}', str(value.get('id', ''))):
            return {}
        if normalize_domain(value.get('domain')) != value['domain']:
            return {}
        if value.get('status') not in ('queued', 'running', 'expired', 'failed', 'success'):
            return {}
        for field in ('created', 'started', 'finished'):
            if field in value and not isinstance(value[field], (int, float)):
                return {}
        return value
    except (OSError,ValueError):
        return {}


def ready():
    try:
        return 0<=time.time()-float(path('heartbeat').read_text())<90
    except (OSError,ValueError):
        return False


def write(value):
    atomic_write(path('state.json'),json.dumps(value,ensure_ascii=False).encode())


def enqueue(domain, owner):
    domain=normalize_domain(domain)
    with locked():
        current=state()
        if current.get('status') in ('queued','running'):
            raise ValueError('Já existe uma alteração de domínio pendente.')
        new={'id':secrets.token_hex(16),'domain':domain,'owner':owner,'status':'queued','created':time.time()}
        write(new)
        return new


def claim():
    with locked():
        atomic_write(path('heartbeat'),str(time.time()).encode())
        value=state()
        if value.get('status') == 'running' and time.time() - value.get('started', 0) > 1800:
            # A restart or interrupted worker must not repeat a mutating operation.
            value['status'] = 'failed'; value['finished'] = time.time(); write(value)
        if value.get('status')!='queued':
            return ''
        if time.time()-value.get('created',0)>600:
            value['status']='expired';write(value);return ''
        domain=normalize_domain(value['domain'])
        if not re.fullmatch(r'[0-9a-f]{32}',value.get('id','')):
            raise ValueError('Invalid job')
        value['status']='running';value['started']=time.time();write(value)
        return value['id']+' '+domain


def finish(identifier,status):
    if not re.fullmatch(r'[0-9a-f]{32}',identifier) or status not in ('success','failed'):
        raise ValueError('Invalid result')
    with locked():
        value=state()
        if value.get('id')!=identifier or value.get('status')!='running':
            raise ValueError('Invalid job')
        value['status']=status;value['finished']=time.time();write(value)
