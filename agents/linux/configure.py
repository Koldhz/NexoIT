#!/usr/bin/python3
"""Shared privileged configurator: CLI or private stdin from the desktop UI."""
import base64
import getpass
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

MAX_CODE = 100000
DIRECTORY = Path('/etc/nexoit-agent')


def validate(url, token, ca):
    url = url.rstrip('/')
    parsed = urlsplit(url)
    # Never accept an alternate protocol, embedded credentials or an arbitrary path.
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path or not re.fullmatch(r'[A-Za-z0-9_-]{43}', token)
            or any(ord(c) <= 32 for c in url)):
        raise ValueError('Invalid address or token')
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise ValueError('Invalid port')
    if ca:
        if len(ca) > 65536:
            raise ValueError('Invalid CA')
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=ca.decode('ascii'))
    return url, token, ca


def parse_code(code):
    """The code contains a secret; callers must not log it or put it in argv."""
    code = code.strip()
    if not code.startswith('NEXO1.') or not 6 < len(code) <= MAX_CODE:
        raise ValueError('Invalid code')
    payload = json.loads(base64.b64decode(code[6:], validate=True))
    ca = None
    if payload['ca']:
        ca = ssl.DER_cert_to_PEM_cert(base64.b64decode(payload['ca'], validate=True)).encode('ascii')
    return validate(payload['url'], payload['token'], ca)


def atomic_file(path, data, mode):
    # The directory is root-owned; the dedicated service can only read its files.
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.nexoit-')
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        subprocess.run(['chown', 'root:nexoit-agent', temporary], check=True)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def configure(url, token, ca):
    DIRECTORY.mkdir(mode=0o750, exist_ok=True)
    os.chmod(DIRECTORY, 0o750)
    subprocess.run(['chown', 'root:nexoit-agent', str(DIRECTORY)], check=True)
    config = {'url': url, 'token': token}
    if ca:
        dest = DIRECTORY / 'ca.crt'
        atomic_file(dest, ca, 0o644)
        config['ca'] = str(dest)
    atomic_file(DIRECTORY / 'config.json', json.dumps(config).encode(), 0o640)
    if not ca:
        (DIRECTORY / 'ca.crt').unlink(missing_ok=True)
    subprocess.run(['systemctl', 'enable', '--now', 'nexoit-agent.timer'], check=True)
    print('Executando a primeira coleta...', flush=True)
    return subprocess.run(['systemctl', 'start', 'nexoit-agent.service'], check=False).returncode == 0


def main():
    if os.geteuid() != 0:
        print('Execute com sudo.', file=sys.stderr)
        return 4
    private_stdin = sys.argv[1:] == ['--stdin']
    if sys.argv[1:] and not private_stdin:
        return 2
    try:
        if private_stdin:
            # No interactive prompt and no secret in the process command line.
            raw = sys.stdin.read(MAX_CODE + 2)
            if len(raw.rstrip('\r\n')) > MAX_CODE:
                raise ValueError('Invalid code')
            values = parse_code(raw)
        else:
            code = getpass.getpass('Código de instalação NexoIT (Enter para configurar manualmente): ').strip()
            if code:
                values = parse_code(code)
            else:
                url = input('Endereço HTTPS do NexoIT: ').strip()
                token = getpass.getpass('Token do dispositivo: ').strip()
                ca_path = input('Certificado CA local (.crt; Enter se domínio público): ').strip()
                values = validate(url, token, Path(ca_path).read_bytes() if ca_path else None)
    except (KeyError, TypeError, AttributeError, ValueError, OSError, EOFError):
        print('Código, URL, token ou certificado inválido.', file=sys.stderr)
        return 2
    try:
        sent = configure(*values)
    except (OSError, subprocess.SubprocessError):
        print('Não foi possível configurar o serviço. Confira as permissões e o systemd.', file=sys.stderr)
        return 4
    if not sent:
        if not private_stdin:
            subprocess.run(['journalctl', '-u', 'nexoit-agent.service', '-n', '8', '--no-pager'], check=False)
        print('Primeiro envio falhou. O agente tentará novamente a cada 15 minutos.', file=sys.stderr)
        return 3
    print('Sucesso: primeiro inventário recebido pelo NexoIT. Confira em Dispositivos.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
