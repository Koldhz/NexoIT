"""Fila local de restauração, independente do banco que será substituído."""
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager, closing
from pathlib import Path

from django.conf import settings
from .connector_config import encryption
from scripts.restore_snapshot import prepare_payload

MAX_UPLOAD = 360 * 1024 * 1024


def inbox():
    directory = settings.DATA_DIR / 'restore-inbox'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


@contextmanager
def locked():
    # Lock separado do backup: o processo host não depende do SQLite para obter estado.
    with (inbox()/'.lock').open('a+b') as file:
        if os.name == 'nt':
            import msvcrt
            if file.seek(0, 2) == 0:
                file.write(b'0'); file.flush()
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            file.seek(0)
            if os.name == 'nt':
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def atomic_write(path, content):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.restore-')
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(content); file.flush(); os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def read_state():
    path = inbox()/'state.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


def write_state(state):
    # The journal lives outside SQLite, so replacing the database cannot erase it.
    old = read_state()
    if old.get('id') and old.get('id') != state.get('id'):
        if old.get('status') == 'validated' and old.get('expires',0) <= time.time():
            old['status'] = 'expired'
        archive(old)
    atomic_write(inbox()/'state.json', json.dumps(state, ensure_ascii=False).encode())
    if state.get('status') in ('success', 'failed', 'cancelled', 'expired'):
        archive(state)


def archive(state):
    identifier = state.get('id', '')
    if not re.fullmatch(r'[0-9a-f]{32}', identifier):
        return
    directory = inbox()/'history'
    directory.mkdir(mode=0o700, exist_ok=True)
    # Explicit allowlist: never archive credentials or uploaded file content.
    fields = ('id','status','owner','name','size','created','queued','started','finished','error')
    entry = {name:state[name] for name in fields if name in state}
    atomic_write(directory/(identifier+'.json'), json.dumps(entry, ensure_ascii=False).encode())


def history():
    directory = inbox()/'history'
    entries = {}
    if directory.exists():
        for path in directory.glob('*.json'):
            try:
                entry = json.loads(path.read_text(encoding='utf-8'))
                if entry.get('id'):
                    entries[entry['id']] = entry
            except (ValueError, OSError):
                continue
    current = read_state()
    if current.get('id'):
        entries[current['id']] = current
    return sorted(entries.values(), key=lambda entry: entry.get('created',0), reverse=True)


def purge_payload():
    for name in ('backup.nexobak','key.enc','validation.sqlite3'):
        (inbox()/name).unlink(missing_ok=True)


def heartbeat():
    atomic_write(inbox()/'heartbeat', str(time.time()).encode())


def executor_ready():
    try:
        return time.time()-float((inbox()/'heartbeat').read_text()) < 90
    except (OSError, ValueError):
        return False


def stage(upload, key_file, user_id):
    if upload.size <= 0 or upload.size > MAX_UPLOAD or (key_file and key_file.size > 512):
        raise ValueError('Arquivo acima do limite permitido.')
    key = key_file.read(513).strip() if key_file else settings.SECRET_KEY.encode()
    if not re.fullmatch(rb'[A-Za-z0-9_-]{50,256}', key):
        raise ValueError('Arquivo de chave inválido.')
    with locked():
        state = read_state()
        if state.get('status') in ('queued','running') or (state.get('status') == 'validated' and state.get('expires',0)>time.time()):
            raise ValueError('Já existe uma restauração pendente. Confirme ou cancele primeiro.')
        purge_payload()
        if shutil.disk_usage(settings.DATA_DIR).free < upload.size * 2 + 32 * 1024 * 1024:
            raise ValueError("Espaço insuficiente para validar o backup.")
        payload = upload.read(MAX_UPLOAD+1)
        candidate = inbox()/'validation.sqlite3'
        try:
            prepare_payload(candidate, key, payload, settings.DATA_DIR)
            with closing(sqlite3.connect(candidate)) as db:
                if not db.execute('SELECT 1 FROM auth_user WHERE is_superuser=1 AND is_active=1 LIMIT 1').fetchone():
                    raise ValueError('Backup sem administrador ativo.')
            atomic_write(inbox()/'backup.nexobak', payload)
            atomic_write(inbox()/'key.enc', encryption('restore queue').encrypt(key))
            state = {'id':secrets.token_hex(16), 'owner':user_id, 'status':'validated', 'created':time.time(),
                     'expires':time.time()+900, 'name':Path(upload.name).name[:120], 'size':len(payload)}
            write_state(state)
            return state
        except Exception:
            purge_payload()
            raise
        finally:
            candidate.unlink(missing_ok=True)


def confirm(job_id, user_id):
    with locked():
        state = read_state()
        if state.get('id') != job_id or state.get('owner') != user_id or state.get('status') != 'validated' or state.get('expires',0)<=time.time():
            raise ValueError('Validação expirada ou não pertencente à sessão.')
        if not executor_ready():
            raise ValueError('Executor de restauração indisponível.')
        state.update(status='queued', queued=time.time())
        write_state(state)


def cancel(job_id, user_id):
    with locked():
        state=read_state()
        if state.get('id') != job_id or state.get('owner') != user_id or state.get('status') != 'validated':
            raise ValueError('Solicitação não pode ser cancelada.')
        purge_payload()
        state.update(status='cancelled')
        write_state(state)


def claim():
    with locked():
        heartbeat()
        state=read_state()
        if state.get('status') == 'validated' and state.get('expires',0)<=time.time():
            purge_payload(); state.update(status='expired'); write_state(state)
        elif state.get('status') == 'running' and time.time()-state.get('started',0)>1800:
            # Não repita automaticamente uma operação destrutiva após uma queda.
            purge_payload(); state.update(status='failed', error='RST-INTERRUPTED'); write_state(state)
        elif state.get('status') == 'queued':
            if time.time()-state.get('queued',0)>900:
                purge_payload(); state.update(status='expired'); write_state(state)
                return ''
            state.update(status='running', started=time.time())
            write_state(state)
            return state['id']
        return ''


def export(job_id, kind):
    with locked():
        state=read_state()
        if state.get('id') != job_id or state.get('status') != 'running':
            raise ValueError('Solicitação inválida.')
        if kind == 'key':
            return encryption('restore queue').decrypt((inbox()/'key.enc').read_bytes())+b'\n'
        return (inbox()/'backup.nexobak').read_bytes()


def finish(job_id, status):
    with locked():
        state=read_state()
        if state.get('id') != job_id or state.get('status') != 'running':
            raise ValueError('Solicitação inválida.')
        purge_payload()
        state.update(status=status, finished=time.time())
        if status == 'failed':
            state['error']='RST-FAIL'
        write_state(state)
