from datetime import datetime, timezone as dt_timezone
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from panel.integration_http import read_json
from panel.models import ServiceMonitor, SyncState


class Command(BaseCommand):
    help = 'Importa os monitores da página interna do Uptime Kuma.'

    def handle(self, *args, **options):
        if not settings.KUMA_STATUS_URL:
            return
        SyncState.objects.update_or_create(key='monitoring', defaults={'last_attempt': timezone.now()})
        try:
            page = read_json(settings.KUMA_STATUS_URL)
            data = read_json(settings.KUMA_HEARTBEAT_URL)
            monitors = [item for group in page['publicGroupList'] for item in group['monitorList']]
            prepared = []
            for monitor in monitors:
                pk = int(monitor['id'])
                beats = data.get('heartbeatList', {}).get(str(pk), [])
                last = beats[-1] if beats else {}
                checked = datetime.fromisoformat(last['time'].replace('Z', '+00:00')) if last.get('time') else None
                if checked and timezone.is_naive(checked):
                    checked = checked.replace(tzinfo=dt_timezone.utc)
                uptime = data.get('uptimeList', {}).get(f'{pk}_24')
                prepared.append((pk, {'name': monitor['name'][:160], 'status': {0:'down', 1:'up', 2:'pending', 3:'maintenance'}.get(last.get('status'), 'unknown'),
                    'checked_at': checked, 'latency_ms': last.get('ping'), 'uptime_24h': float(uptime) * 100 if uptime is not None else None,
                    'samples': [{'status': {0:'down',1:'up',2:'pending',3:'maintenance'}.get(beat.get('status'),'unknown'), 'time':beat.get('time',''), 'ping':beat.get('ping')} for beat in beats[-40:]]}))
            with transaction.atomic():
                for pk, values in prepared:
                    ServiceMonitor.objects.update_or_create(external_id=pk, defaults=values)
                ServiceMonitor.objects.exclude(external_id__in=[pk for pk, _ in prepared]).delete()
                SyncState.objects.update_or_create(key='monitoring', defaults={'last_success': timezone.now(), 'error': ''})
            self.stdout.write(f'{len(prepared)} monitores sincronizados.')
        except Exception as exc:
            SyncState.objects.update_or_create(key='monitoring', defaults={'error': 'Falha ao consultar Uptime Kuma. Dados anteriores preservados.'})
            raise CommandError(f'Falha no monitoramento ({type(exc).__name__}).') from None
