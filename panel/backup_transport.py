"""Transporte de cópias cifradas para pasta, compartilhamento de rede ou rclone."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from django.conf import settings
from .backup_errors import BackupFailure, require_space, rclone_error
from .backup_files import digest
from .connector_config import encryption
from .cloud_backup import config_path

LIMIT = 256 * 1024 * 1024

def remote(config, name):
    return config['destination'].rstrip('/') + '/' + name

def rclone(*args):
    binary = shutil.which('rclone')
    if not binary:
        raise BackupFailure('rclone não encontrado no servidor.')
    config = config_path()
    flags = ['--config', str(config)] if config.exists() or os.environ.get('RCLONE_CONFIG') else []
    result = subprocess.run([binary,*args,*flags,'--retries','1','--contimeout','10s','--timeout','60s'],
                            timeout=180, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if result.returncode:
        raise rclone_error(result.stderr)
    return result.stdout

def verify_remote(config,name,checksum):
    # Mesmo provedores sem hash nativo podem ser verificados por leitura do objeto.
    lines=rclone('hashsum','SHA256',remote(config,name),'--download').strip().splitlines()
    if len(lines)!=1 or not lines[0].split() or lines[0].split()[0].lower()!=checksum:
        raise BackupFailure('O objeto remoto não corresponde ao SHA-256 esperado.')

def folder(config):
    target = Path(config['destination'])
    if not target.is_dir():
        raise FileNotFoundError('destino')
    if config["method"] == "network":
        if os.name == "nt":
            # UNC ou unidade mapeada de rede; não aceite uma pasta local por engano.
            import ctypes
            if not target.anchor.startswith(chr(92)*2) and ctypes.windll.kernel32.GetDriveTypeW(target.anchor) != 4:
                raise BackupFailure("O destino não é um compartilhamento de rede acessível. Confira a montagem.")
        else:
            # Sem a montagem, um caminho /mnt pode virar uma pasta local e esconder a falha da rede.
            if not any(p.is_mount() and p != Path(p.anchor) for p in (target,*target.parents)):
                raise BackupFailure("A montagem de rede não está disponível. Confira SMB/NFS antes de copiar.")
    if target.resolve().is_relative_to(settings.DATA_DIR.resolve()):
        raise BackupFailure('Escolha um destino fora do armazenamento local do NexoIT.')
    return target

def transfer(config, name, payload):
    checksum = hashlib.sha256(payload).hexdigest()
    if config['method'] in ('folder','network'):
        destination = folder(config)
        require_space(destination, len(payload))
        fd, temporary = tempfile.mkstemp(prefix='.nexoit-', suffix='.partial', dir=destination)
        try:
            with os.fdopen(fd, 'wb') as out:
                out.write(payload)
                out.flush()
                os.fsync(out.fileno())
            if digest(temporary) != checksum:
                raise BackupFailure('A cópia não passou na verificação de integridade.')
            os.replace(temporary, destination / name)
        finally:
            Path(temporary).unlink(missing_ok=True)
    elif config['method'] == 'rclone':
        require_space(settings.DATA_DIR, len(payload))
        with tempfile.TemporaryDirectory(dir=settings.DATA_DIR) as staging:
            path = Path(staging) / name
            path.write_bytes(payload)
            rclone('copyto', str(path), remote(config,name))
            verify_remote(config,name,checksum)
    else:
        raise BackupFailure('Método de destino inválido.')
    return checksum

def test_destination(config):
    """Testa leitura, escrita e remoção de um arquivo próprio, sem dados de usuários."""
    name = '.nexoit-probe-'+uuid.uuid4().hex
    payload = b'NexoIT destination test'
    transfer(config,name,payload)
    if config['method'] in ('folder','network'):
        path = folder(config)/name
        if digest(path) != hashlib.sha256(payload).hexdigest():
            raise BackupFailure('O arquivo de teste não pôde ser conferido.')
        path.unlink()
    else:
        rclone('deletefile',remote(config,name))

def copy_snapshot(config, artifact, source):
    if source.stat().st_size > LIMIT:
        raise BackupFailure('Snapshot acima do limite de 256 MiB da cópia externa. Use um mecanismo de backup externo dedicado.')
    if digest(source) != artifact.sha256:
        raise BackupFailure('Snapshot local foi alterado ou corrompido. Cópia externa interrompida.')
    return transfer(config, artifact.filename+'.nexobak', encryption('snapshot export').encrypt(source.read_bytes()))
