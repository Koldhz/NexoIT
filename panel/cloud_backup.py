"""Importação local de uma conta rclone autorizada em um computador com navegador."""
import configparser
import json
import os
import secrets
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError


BACKENDS = {'gdrive': 'drive', 'onedrive': 'onedrive', 'dropbox': 'dropbox'}
COMMON = {'type', 'token', 'client_id', 'client_secret'}
OPTIONS = {
    'drive': COMMON | {'scope', 'root_folder_id', 'team_drive'},
    'onedrive': COMMON | {'drive_id', 'drive_type', 'region'},
    'dropbox': COMMON,
}


def config_path():
    return Path(os.environ.get('RCLONE_CONFIG') or settings.DATA_DIR / 'rclone.conf')


def parser():
    return configparser.ConfigParser(interpolation=None, strict=True)


def parse_account(upload, provider, remote_name=''):
    """Importa somente um backend conhecido e opções esperadas, nunca URLs arbitrárias."""
    if provider not in BACKENDS or upload.size > 65536:
        raise ValidationError('Escolha Google Drive, OneDrive ou Dropbox e um arquivo de até 64 KiB.')
    try:
        doc = parser()
        doc.read_string(upload.read().decode('utf-8-sig'))
        if doc.defaults():
            raise ValueError()
        backend = BACKENDS[provider]
        matches = [name for name in doc.sections() if doc[name].get('type') == backend and (not remote_name or name == remote_name)]
        if len(matches) != 1:
            raise ValidationError('Informe o nome exato de uma conta do provedor escolhido no arquivo.')
        account = dict(doc[matches[0]])
        if set(account) - OPTIONS[backend]:
            raise ValidationError('A conta contém opções avançadas não aceitas na importação. Configure-a pelo rclone no servidor.')
        if any('\r' in value or '\n' in value or '\x00' in value for value in account.values()):
            raise ValueError()
        token = json.loads(account['token'])
        if not isinstance(token, dict) or not isinstance(token.get('access_token'), str) or not token.get('access_token'):
            raise ValueError()
        if not isinstance(token.get('refresh_token'), str) or not token.get('refresh_token'):
            raise ValidationError('A conta não possui autorização renovável. Autorize novamente no rclone.')
        if backend == 'onedrive' and not (account.get('drive_id') and account.get('drive_type') in {'personal','business','documentLibrary'}):
            raise ValidationError('Conclua a seleção da unidade OneDrive no rclone antes de exportar.')
        return account
    except (UnicodeError, configparser.Error, ValueError, KeyError, TypeError):
        raise ValidationError('Arquivo rclone.conf inválido ou sem autorização completa.') from None


def import_account(account, provider):
    """O chamador mantém backup_lock, compartilhado com o worker e renovação OAuth."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = parser()
    if path.exists():
        try:
            with path.open(encoding='utf-8') as file:
                doc.read_file(file)
        except (OSError, UnicodeError, configparser.Error):
            raise ValidationError('A configuração rclone existente não pode ser importada automaticamente.') from None
    name = 'nexoit-' + provider + '-' + secrets.token_hex(4)
    doc[name] = account
    fd, tmp = tempfile.mkstemp(prefix='.rclone-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            doc.write(file)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return name
