"""Run an isolated real HTTP smoke test without touching the user's database."""
from http.cookiejar import CookieJar
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='nexoit-smoke-') as temp:
        env = {k: v for k, v in os.environ.items() if not k.startswith(('DJANGO_', 'OSTICKET_', 'KUMA_', 'GRAPH_', 'SHAREPOINT_', 'INVENTORY_', 'SERVER_ACCESS_'))}
        env.update({'DJANGO_SETTINGS_MODULE': 'config.settings', 'DATA_DIR': temp, 'DEBUG': 'false', 'NEXOIT_LOCAL_TEST': 'true',
                    'SECRET_KEY': secrets.token_urlsafe(64), 'CSRF_TRUSTED_ORIGINS': '', 'ALLOWED_HOSTS': '127.0.0.1,localhost'})
        os.environ.clear()
        os.environ.update(env)
        sys.path.insert(0, str(root))
        import django
        django.setup()
        from django.core.management import call_command
        from django.contrib.auth import get_user_model
        from panel.models import Equipment, BackupJob, BackupEvent
        call_command('migrate', verbosity=0, interactive=False)
        password = secrets.token_urlsafe(32)
        get_user_model().objects.create_superuser('smoke-admin', password=password)
        asset = Equipment.objects.create(kind='other', description='Smoke asset', state='stock')
        backup_job = BackupJob.objects.create(name='Smoke Auto', target='NexoIT SQLite', frequency_hours=24, auto_snapshot=True)
        call_command('run_due_local_backups', verbosity=0)
        assert BackupEvent.objects.filter(job=backup_job, source='snapshot', result='success').exists()
        assert len(list((Path(temp)/'verified-backups').glob('*.sqlite3'))) == 1
        call_command('run_due_local_backups', verbosity=0)
        assert BackupEvent.objects.filter(job=backup_job).count() == 1
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        cookies = CookieJar()
        opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(cookies))
        proc = subprocess.Popen([sys.executable, str(root/'manage.py'), 'runserver', f'127.0.0.1:{port}', '--noreload', '--insecure'], cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(30):
                if proc.poll() is not None:
                    raise RuntimeError('Server exited before startup')
                try:
                    with opener.open(url+'/health/', timeout=1) as r:
                        assert r.read() == b'ok'
                    break
                except OSError:
                    time.sleep(1)
            else:
                raise RuntimeError('Loopback server did not respond')
            assert b'Entrar no painel' in opener.open(url+'/login/').read()
            csrf = next(c.value for c in cookies if c.name == 'nexoit_csrf')
            data = urlencode({'username': 'smoke-admin', 'password': password, 'csrfmiddlewaretoken': csrf}).encode()
            with opener.open(Request(url+'/login/', data=data)) as response:
                assert response.geturl() == url+'/' and response.status == 200
            for path in ['/inventario/', '/administracao/integracoes/', '/seguranca/mfa/', '/manutencoes/', '/conhecimento/local/', '/static/panel.css']:
                with opener.open(url+path) as response:
                    assert response.status == 200 and response.read(16)
            with opener.open(url+f'/ativos/{asset.pk}/qr.png') as response:
                assert response.headers.get_content_type() == 'image/png' and response.read(8) == b'\x89PNG\r\n\x1a\n'
            print('HTTP local, login com CSRF, áreas administrativas, CSS e QR PNG: OK')
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            from django.db import connections
            connections.close_all()


if __name__ == '__main__':
    main()
