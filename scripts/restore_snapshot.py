"""Valida um backup cifrado em arquivo novo; aplicação só com os serviços parados."""
import argparse
import base64
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import shutil
import sys
from datetime import datetime, timezone

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

DATA = Path('/app/data')


def prepare_payload(candidate, key, payload, data_dir=DATA):
    if not re.fullmatch(rb'[A-Za-z0-9_-]{50,256}', key):
        raise ValueError('Invalid recovery key')
    if len(payload) > 360 * 1024 * 1024:
        raise ValueError('Backup too large')
    material = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'NexoIT snapshot export v1').derive(key)
    data = Fernet(base64.urlsafe_b64encode(material)).decrypt(payload)
    fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        with closing(sqlite3.connect(candidate)) as db:
            db.execute('PRAGMA journal_mode=DELETE')
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Invalid SQLite')
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'auth_user','django_migrations','panel_backupjob','panel_backupartifact'}.issubset(tables):
                raise ValueError('Not a NexoIT backup')
            # Sessões da VM de origem não devem ser reaproveitadas em outra instalação.
            with db:
                db.execute('DELETE FROM django_session')
                db.execute("DELETE FROM panel_syncstate WHERE key IN ('backup-worker','backup-copy','backup-test','backup-retention')")
                now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
                for pk, name in db.execute('SELECT id,filename FROM panel_backupartifact WHERE local_deleted_at IS NULL').fetchall():
                    if not re.fullmatch(r'nexoit-[0-9a-f]{32}\.sqlite3', name) or not (data_dir/'verified-backups'/name).is_file():
                        db.execute('UPDATE panel_backupartifact SET local_deleted_at=? WHERE id=?', (now, pk))
                db.execute('UPDATE panel_backupjob SET run_requested_at=?, last_attempt_at=NULL WHERE active=1 AND auto_snapshot=1', (now,))
    except Exception:
        candidate.unlink(missing_ok=True)
        raise


def prepare(candidate):
    key = sys.stdin.buffer.readline(513).rstrip(b'\r\n')
    payload = sys.stdin.buffer.read(360 * 1024 * 1024 + 1)
    prepare_payload(candidate, key, payload, DATA)


def apply(candidate):
    # Antes de chamar, o operador já parou web, worker e proxy e guardou snapshot do destino.
    live = DATA/'nexoit.sqlite3'
    if not candidate.is_file():
        raise ValueError('Candidate missing')
    old = DATA/'backups'/('before-restore-'+candidate.stem)
    old.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ('nexoit.sqlite3','nexoit.sqlite3-wal','nexoit.sqlite3-shm'):
        path = DATA/name
        if path.exists():
            os.replace(path, old/name)
    os.replace(candidate, live)
    # Uma cópia restaurada não deve começar a sincronizar serviços da origem sem revisão.
    (DATA/'restore-review-required').touch(mode=0o600)


def rollback(filename):
    source = DATA/'backups'/filename
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Rollback source invalid')
    candidate = DATA/('restore-rollback-'+filename)
    shutil.copy2(source,candidate)
    apply(candidate)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare','apply','rollback'])
    parser.add_argument('filename')
    args = parser.parse_args()
    if args.action == 'rollback':
        if not re.fullmatch(r'before-restore-[0-9-]+\.sqlite3', args.filename):
            raise ValueError('Invalid rollback filename')
        rollback(args.filename)
        print('Banco anterior recuperado.')
        return
    if not re.fullmatch(r'restore-[0-9-]+\.sqlite3', args.filename):
        raise ValueError('Invalid filename')
    (prepare if args.action == 'prepare' else apply)(DATA/args.filename)
    print('Snapshot preparado e validado.' if args.action == 'prepare' else 'Snapshot aplicado offline.')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('Falha na restauração. Confira a chave, o arquivo, os backups prévios e o espaço em disco.', file=sys.stderr)
        sys.exit(1)
