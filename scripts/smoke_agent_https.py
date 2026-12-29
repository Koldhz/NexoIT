"""Test actual Windows agent -> isolated Django endpoint via verified TLS."""
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
from wsgiref.simple_server import make_server, WSGIRequestHandler

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


class HTTPSHandler(WSGIRequestHandler):
    def get_environ(self):
        env = super().get_environ()
        env['HTTPS'] = 'on'
        return env

    def log_message(self, fmt, *args):
        pass


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='nexoit-https-smoke-') as directory:
        path = Path(directory)
        env = {k: v for k, v in os.environ.items() if not k.startswith(('DJANGO_', 'OSTICKET_', 'KUMA_', 'GRAPH_', 'SHAREPOINT_', 'INVENTORY_', 'SERVER_ACCESS_'))}
        env.update({'DJANGO_SETTINGS_MODULE': 'config.settings', 'DATA_DIR': str(path), 'DEBUG': 'false', 'NEXOIT_LOCAL_TEST': 'true',
            'SECRET_KEY': secrets.token_urlsafe(64), 'CSRF_TRUSTED_ORIGINS': '', 'ALLOWED_HOSTS': '127.0.0.1,localhost'})
        os.environ.clear()
        os.environ.update(env)
        sys.path.insert(0, str(root))
        import django
        django.setup()
        from django.core.management import call_command
        from django.core.wsgi import get_wsgi_application
        from django.db import connections
        from panel.models import InventoryDevice
        call_command('migrate', verbosity=0, interactive=False)
        token = secrets.token_urlsafe(32)
        source = InventoryDevice.objects.create(name='smoke-agent', token_hash=hashlib.sha256(token.encode()).hexdigest())
        # Ephemeral, self-signed test certificate; explicitly trusted only by the test client.
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'NexoIT isolated test')])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(key, hashes.SHA256()))
        cert_path, key_path = path/'ca.pem', path/'server.key'
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        server = make_server('127.0.0.1', 0, get_wsgi_application(), handler_class=HTTPSHandler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_path, key_path)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        address = f'https://127.0.0.1:{server.server_port}'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            command = [sys.executable, str(root/'scripts'/'inventory_agent.py')]
            client_env = {**env, 'NEXOIT_URL': address, 'NEXOIT_DEVICE_TOKEN': token, 'NO_PROXY': '127.0.0.1', 'SSL_CERT_FILE': str(cert_path)}
            good = subprocess.run(command, env=client_env, capture_output=True, timeout=30)
            if good.returncode:
                raise RuntimeError('HTTPS agent did not submit successfully')
            source.refresh_from_db()
            assert source.last_seen is not None and source.hardware['hostname']
            # A different token cannot modify the report.
            bad = subprocess.run(command, env={**client_env, 'NEXOIT_DEVICE_TOKEN': secrets.token_urlsafe(32)}, capture_output=True, timeout=30)
            assert bad.returncode != 0
            untrusted = {k: v for k, v in client_env.items() if k not in {'SSL_CERT_FILE', 'SSL_CERT_DIR'}}
            assert subprocess.run(command, env=untrusted, capture_output=True, timeout=30).returncode != 0
            print('Agent HTTPS with certificate validation, actual collection and denied invalid token: OK')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            connections.close_all()


if __name__ == '__main__':
    main()
