"""Recupera a configuração efetiva do container sem imprimir segredos."""
import json
import os
from pathlib import Path
import subprocess
import sys


def extract_env(container, image):
    def parse(items):
        return dict(item.split('=', 1) for item in items if '=' in item)

    active = parse(container['Config']['Env'])
    defaults = parse(image['Config']['Env'])
    # Mantemos também configurações opcionais de integrações que estavam em uso.
    result = {key: value for key, value in active.items() if defaults.get(key) != value}
    for key in ('DEBUG', 'NEXOIT_LOCAL_TEST', 'DATA_DIR', 'RCLONE_CONFIG'):
        result.pop(key, None)  # definidos pelo próprio Compose
    required = ('SECRET_KEY', 'PANEL_HOST', 'PANEL_PORT', 'BIND_IP', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS')
    if any(not result.get(key) for key in required) or len(result['SECRET_KEY']) < 50:
        raise ValueError('Configuração original incompleta; não gere uma nova chave.')
    return result


def dotenv(values):
    # Aspas simples impedem expansão de $, # e espaços pelo Compose.
    import re
    for key, value in sorted(values.items()):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key) or any(char in value for char in "\r\n'\\"):
            raise ValueError('Configuração contém valor complexo; recuperação manual necessária.')
        if re.fullmatch(r'[A-Za-z0-9_./,:@%+=-]+', value):
            yield f'{key}={value}\n'
        else:
            yield f"{key}='{value}'\n"


def inspect(*args):
    return json.loads(subprocess.check_output(['docker', *args], text=True))[0]


def main():
    target = Path(sys.argv[1])
    container = inspect('inspect', 'nexo-it-panel-web-1')
    image = inspect('image', 'inspect', container['Image'])
    data = ''.join(dotenv(extract_env(container, image)))
    # Nunca sobrescreve arquivo existente; protege a chave no disco.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as file:
        file.write(data)
    print('Configuração original recuperada sem revelar credenciais.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        print('Falha ao recuperar a configuração original. Não crie uma nova chave.', file=sys.stderr)
        sys.exit(1)
