"""Encrypted, administrator-configured connectors, shared by web and worker."""
import base64
import json
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from .models import ConnectorConfig

KEYS = {
    'osticket': ('OSTICKET_HOST', 'OSTICKET_PORT', 'OSTICKET_NAME', 'OSTICKET_USER',
                 'OSTICKET_PASSWORD', 'OSTICKET_PREFIX', 'OSTICKET_TLS_CA', 'OSTICKET_TIME_ZONE',
                 'OSTICKET_URL', 'OSTICKET_SLA_URL', 'OSTICKET_SLA_TOKEN'),
    'monitoring': ('KUMA_STATUS_URL', 'KUMA_HEARTBEAT_URL', 'KUMA_ADMIN_URL'),
    'backup': (),
}

def encryption(purpose):
    # Derivamos uma chave diferente para cada finalidade, sem armazenar o segredo em texto puro.
    material = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                    info=('NexoIT ' + purpose + ' v1').encode()).derive(settings.SECRET_KEY.encode())
    return Fernet(base64.urlsafe_b64encode(material))

def saved(kind):
    item = ConnectorConfig.objects.filter(key=kind).first()
    if item is None:
        return None
    return json.loads(encryption('connector').decrypt(item.encrypted.encode()))

def effective(kind):
    # Configuração feita pelo administrador tem prioridade sobre a configuração de ambiente.
    # Uma configuração desativada também precisa prevalecer, para não reativar um conector antigo.
    value = saved(kind)
    if value is not None:
        if kind == 'backup':
            return value if value.get('enabled') else {}
        return {key: value.get(key, '' if key != 'OSTICKET_PORT' else 3306) if value.get('enabled') else
                (3306 if key == 'OSTICKET_PORT' else '') for key in KEYS[kind]}
    return {key: getattr(settings, key) for key in KEYS[kind]}

def save(kind, value):
    # Guardamos o conjunto de campos cifrado; o worker consegue lê-lo sem reiniciar o servidor.
    encrypted = encryption('connector').encrypt(json.dumps(value).encode()).decode()
    ConnectorConfig.objects.update_or_create(key=kind, defaults={'encrypted': encrypted})
