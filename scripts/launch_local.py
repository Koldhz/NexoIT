"""One-click development/test launcher. Never loads production configuration."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
CORE = {'Django': '5.2.20', 'PyMySQL': '1.1.3', 'Pillow': '13.0.0', 'cryptography': '50.0.2'}


def ready(python):
    # Verifica se o Python tem exatamente as dependências que este release exige.
    probe = 'import importlib.metadata as m, json; print(json.dumps({p:m.version(p) for p in ' + repr(list(CORE)) + '}))'
    try:
        import json
        result = subprocess.run([str(python), '-c', probe], text=True, capture_output=True, timeout=15, check=True)
        return json.loads(result.stdout) == CORE
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def get_runtime():
    # Preferimos o ambiente virtual da própria instalação, para manter dependências isoladas.
    local = ROOT / '.venv' / 'Scripts' / 'python.exe'
    if ready(local):
        return local
    # Reuse an already validated interpreter read-only; never install into the original panel environment.
    if ready(sys.executable):
        return Path(sys.executable)
    print('Preparando ambiente Python independente...', flush=True)
    if not local.exists():
        venv.EnvBuilder(with_pip=True).create(ROOT / '.venv')
    subprocess.run([str(local), '-m', 'pip', 'install', '--disable-pip-version-check', '-r', str(ROOT / 'requirements-local.txt')], check=True, cwd=ROOT)
    if not ready(local):
        raise RuntimeError('As dependências obrigatórias não puderam ser validadas.')
    return local


def local_environment():
    # A chave fica no diretório de dados e não muda quando o painel é reiniciado.
    DATA.mkdir(exist_ok=True)
    secret_path = DATA / 'local-secret.key'
    try:
        with secret_path.open('x', encoding='ascii') as file:
            file.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    key = secret_path.read_text(encoding='ascii').strip()
    if len(key) < 50:
        raise RuntimeError('A chave local existente é inválida. Não a substitua sem backup.')
    # Ignore inherited Django/enterprise integration settings. Never contact production.
    env = {name: value for name, value in os.environ.items() if not name.startswith(('DJANGO_', 'OSTICKET_', 'KUMA_', 'SHAREPOINT_', 'GRAPH_', 'INVENTORY_', 'SERVER_ACCESS_'))}
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    env.update({'DEBUG': 'false', 'NEXOIT_LOCAL_TEST': 'true', 'SECRET_KEY': key, 'DATA_DIR': str(DATA),
                'ALLOWED_HOSTS': '127.0.0.1,localhost', 'CSRF_TRUSTED_ORIGINS': '', 'TIME_ZONE': 'America/Sao_Paulo', 'PYTHONUNBUFFERED': '1'})
    return env


def pick_port():
    for port in range(8765, 8780):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(('127.0.0.1', port))
            return port
        except OSError:
            continue
    raise RuntimeError('Nenhuma porta local disponível (8765–8779).')


def main(check_only=False, no_browser=False):
    python = get_runtime()
    env = local_environment()
    command = [str(python), str(ROOT / 'manage.py')]

    def manage(*args, check=True):
        return subprocess.run(command + list(args), cwd=ROOT, env=env, check=check)

    if (DATA / 'nexoit.sqlite3').exists():
        if manage('migrate', '--check', check=False).returncode:
            manage('backup')
    manage('migrate', '--noinput')
    manage('check')
    if check_only:
        print('Preparação local validada. Servidor não iniciado.')
        return
    # Só o loopback pode abrir o ambiente de desenvolvimento; nenhuma porta é publicada na rede.
    port = pick_port()
    url = f'http://127.0.0.1:{port}'
    print(f'Iniciando em {url}. Mantenha esta janela aberta; Ctrl+C encerra.', flush=True)
    process = subprocess.Popen(command + ['runserver', f'127.0.0.1:{port}', '--noreload', '--insecure'], cwd=ROOT, env=env)
    worker = None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        # Abra o navegador apenas quando a aplicação realmente estiver respondendo.
        for _ in range(45):
            if process.poll() is not None:
                raise RuntimeError('O servidor encerrou antes de iniciar.')
            try:
                with opener.open(url + '/health/', timeout=1) as response:
                    if response.status == 200 and response.read(16) == b'ok':
                        worker = subprocess.Popen([str(python), str(ROOT/'scripts'/'sync_loop.py')], cwd=ROOT, env=env)
                        if not no_browser:
                            webbrowser.open(url)
                        break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError('O servidor não respondeu dentro do prazo.')
        process.wait()
    except KeyboardInterrupt:
        print('\nEncerrando NexoIT.')
    finally:
        if worker and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == '__main__':
    try:
        main(check_only='--check-only' in sys.argv, no_browser='--no-browser' in sys.argv)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'Falha na preparação local: {exc}', file=sys.stderr)
        sys.exit(1)
