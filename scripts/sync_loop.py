import os
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections
from django.conf import settings
from django.test.utils import override_settings
from django.utils import timezone
from panel.models import SyncState
from panel.connector_config import effective
from panel.inventory_sharepoint import configured

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
signal.signal(signal.SIGINT, lambda *_: stop.set())
interval = max(60, int(os.getenv('OSTICKET_SYNC_SECONDS', '60')))


def run_backup_loop():
    # Backups não aguardam o ciclo de tickets/monitoramento, que pode depender de rede lenta.
    while not stop.is_set():
        try:
            SyncState.objects.update_or_create(key='backup-worker', defaults={'last_attempt': timezone.now()})
            for command in ('run_due_local_backups', 'test_backup_destination', 'copy_backup_destination', 'cleanup_backups'):
                if stop.is_set():
                    break
                if command != 'run_due_local_backups' and (settings.DATA_DIR/'restore-review-required').exists():
                    continue
                try:
                    call_command(command, **({'scheduled': True} if command == 'cleanup_backups' else {}))
                except CommandError as exc:
                    print(str(exc), file=sys.stderr, flush=True)
                except Exception as exc:
                    print(f'Erro no backup ({type(exc).__name__}); nova tentativa no próximo ciclo.', file=sys.stderr, flush=True)
                finally:
                    close_old_connections()
        except Exception as exc:
            print(f'Worker de backup indisponível ({type(exc).__name__}); nova tentativa.', file=sys.stderr, flush=True)
        finally:
            close_old_connections()
        stop.wait(5)


backup_thread = threading.Thread(target=run_backup_loop, name='nexoit-backups', daemon=True)
backup_thread.start()
while not stop.is_set():
    # O worker é separado do servidor web para não atrasar a navegação.
    commands = ['sync_routine_periods', 'sync_tickets', 'sync_ticket_sla', 'sync_monitors']
    if configured():
        commands.append('sync_inventory_sheet')
    for command in commands:
        if command != 'sync_routine_periods' and (settings.DATA_DIR/'restore-review-required').exists():
            continue
        try:
            kind = {'sync_tickets':'osticket', 'sync_ticket_sla':'osticket', 'sync_monitors':'monitoring'}.get(command)
            # Releia a configuração a cada ciclo, inclusive após uma edição feita pelo navegador.
            if kind:
                with override_settings(**effective(kind)):
                    call_command(command)
            else:
                call_command(command)
        except CommandError as exc:
            print(str(exc), file=sys.stderr, flush=True)
        except Exception as exc:
            print(f'Erro no worker ({type(exc).__name__}); nova tentativa no próximo ciclo.', file=sys.stderr, flush=True)
        finally:
            close_old_connections()
    stop.wait(interval)
backup_thread.join(timeout=10)
