"""Operações de arquivo do backup. Nomes registrados são exclusivos desta instalação."""
import hashlib
import os
import re
from contextlib import contextmanager
from pathlib import Path
from django.conf import settings

PATTERN = re.compile(r'nexoit-[0-9a-f]{32}\.sqlite3\Z')

def digest(path):
    with Path(path).open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()

def local_file(artifact):
    if not PATTERN.fullmatch(artifact.filename):
        raise ValueError('Nome de snapshot inválido')
    return settings.DATA_DIR / 'verified-backups' / artifact.filename

def destination_key(config):
    target = config['destination']
    method = config['method']
    if method in ('folder','network'):
        target = os.path.normcase(os.path.normpath(target))
        method = 'folder'
    return hashlib.sha256((method+'\0'+target.rstrip('/')).encode()).hexdigest()

@contextmanager
def backup_lock():
    """Impede sobreposição entre workers, inclusive após fechar/reabrir o painel."""
    path = settings.DATA_DIR / '.backup-worker.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as file:
        if not file.seek(0,2):
            file.write(b'0')
            file.flush()
        file.seek(0)
        acquired = False
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError:
            pass
        try:
            yield acquired
        finally:
            if acquired:
                file.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(file.fileno(), fcntl.LOCK_UN)
