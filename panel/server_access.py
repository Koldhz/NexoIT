"""Bounded, per-source ingestion and administrator-only Windows access history."""
from datetime import timedelta, timezone as dt_timezone
import hashlib
import hmac
import ipaddress
import json
import re

from django.conf import settings
from django.core.paginator import Paginator
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import ServerAccessSource, ServerAccessEvent
from .views import administrator

EVENTS = {'session': {21: 'Entrada', 23: 'Sessão encerrada', 24: 'Desconexão', 25: 'Reconexão'},
          'security': {4625: 'Falha de autenticação'}}
MAX_BODY = 131072
MAX_RECORD_ID = 2**63 - 1


def error(code, status=400):
    return JsonResponse({'error': code}, status=status)


def validate_event(value, now):
    fields = {'channel', 'record_id', 'event_id', 'occurred_at', 'account', 'ip_address',
              'session_id', 'logon_type', 'failure_code'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError
    channel, event_id = value['channel'], value['event_id']
    if not isinstance(channel, str) or channel not in EVENTS or type(event_id) is not int or event_id not in EVENTS[channel]:
        raise ValueError
    if type(value['record_id']) is not int or not 1 <= value['record_id'] <= MAX_RECORD_ID:
        raise ValueError
    for name, length in [('account', 384), ('session_id', 16), ('logon_type', 2), ('failure_code', 10)]:
        text = value[name]
        if not isinstance(text, str) or len(text) > length or any(ord(c) < 32 for c in text):
            raise ValueError
    if channel == 'session' and not value['account']:
        raise ValueError
    if value['session_id'] and not re.fullmatch(r'[0-9]{1,16}', value['session_id']):
        raise ValueError
    if value['logon_type'] and not re.fullmatch(r'[0-9]{1,2}', value['logon_type']):
        raise ValueError
    if value['failure_code'] and not re.fullmatch(r'0x[0-9a-fA-F]{8}', value['failure_code']):
        raise ValueError
    raw_ip = value['ip_address']
    if raw_ip is not None and (not isinstance(raw_ip, str) or len(raw_ip) > 45):
        raise ValueError
    address = str(ipaddress.ip_address(raw_ip)) if raw_ip else None
    if not isinstance(value['occurred_at'], str) or len(value['occurred_at']) > 40:
        raise ValueError
    occurred = parse_datetime(value['occurred_at'])
    if not occurred or timezone.is_naive(occurred) or occurred > now + timedelta(minutes=2) or occurred.year < 1970:
        raise ValueError
    occurred = occurred.astimezone(dt_timezone.utc)
    return {'channel': channel, 'record_id': value['record_id'], 'event_id': event_id,
            'occurred_at': occurred, 'account': value['account'], 'ip_address': address,
            'session_id': value['session_id'], 'logon_type': value['logon_type'],
            'failure_code': value['failure_code'].lower()}


@csrf_exempt
@require_POST
def ingest(request):
    if not request.is_secure():
        return error('https_required')
    name = request.headers.get('X-Access-Source', '')
    authorization = request.headers.get('Authorization', '')
    if not re.fullmatch(r'[A-Z0-9_-]{1,64}', name) or not re.fullmatch(r'Bearer [A-Za-z0-9_-]{40,128}', authorization):
        return error('unauthorized', 401)
    source = ServerAccessSource.objects.filter(name=name, enabled=True).first()
    try:
        peer = str(ipaddress.ip_address(request.META.get('REMOTE_ADDR', '')))
        if peer in settings.SERVER_ACCESS_PROXY_IPS:
            peer = str(ipaddress.ip_address(request.headers.get('X-Real-IP', '')))
    except ValueError:
        return error('unauthorized', 401)
    supplied = hashlib.sha256(authorization[7:].encode()).hexdigest()
    if not source or source.allowed_ip != peer or not source.token_hash or not hmac.compare_digest(source.token_hash, supplied):
        return error('unauthorized', 401)
    if request.content_type != 'application/json':
        return error('json_required', 415)
    try:
        length = int(request.META.get('CONTENT_LENGTH') or 0)
        if length < 0 or length > MAX_BODY:
            return error('payload_too_large', 413)
        raw = request.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            return error('payload_too_large', 413)
        payload = json.loads(raw)
        if not isinstance(payload, dict) or set(payload) != {'schema_version', 'events', 'gap_detected'}:
            raise ValueError
        if type(payload['schema_version']) is not int or payload['schema_version'] != 1 or type(payload['gap_detected']) is not bool:
            raise ValueError
        events = payload['events']
        if not isinstance(events, list) or len(events) > 100:
            raise ValueError
        now = timezone.now()
        validated = [validate_event(value, now) for value in events]
    except (ValueError, TypeError, OverflowError, UnicodeError):
        return error('invalid_payload')
    created_count = 0
    try:
        with transaction.atomic():
            # Recheck the credential inside the write transaction to respect revocation.
            source = ServerAccessSource.objects.get(pk=source.pk)
            if not source.enabled or source.allowed_ip != peer or not hmac.compare_digest(source.token_hash, supplied):
                return error('unauthorized', 401)
            for values in validated:
                identity = {key: values[key] for key in ('channel', 'record_id', 'occurred_at')}
                defaults = {key: value for key, value in values.items() if key not in identity}
                defaults['notify'] = values['event_id'] in (21, 25, 4625) and values['occurred_at'] >= now - timedelta(minutes=2)
                event, created = ServerAccessEvent.objects.get_or_create(source=source, **identity, defaults=defaults)
                if not created and any(getattr(event, key) != value for key, value in defaults.items() if key != 'notify'):
                    raise ValueError('conflict')
                created_count += int(created)
            source.last_seen_at = now
            if validated:
                latest = max(value['occurred_at'] for value in validated)
                if source.last_event_at is None or latest > source.last_event_at:
                    source.last_event_at = latest
            if payload['gap_detected']:
                source.last_gap_at = now
            source.save(update_fields=['last_seen_at', 'last_event_at', 'last_gap_at'])
    except ValueError:
        return error('event_conflict', 409)
    return JsonResponse({'accepted': len(validated), 'created': created_count})


def serialize(event):
    return {'id': event.pk, 'server': event.source.name, 'kind': event.kind, 'label': event.label,
            'account': event.account or 'Não informado', 'ip': event.ip_address or 'Não informado / console',
            'occurred_at': event.occurred_at.isoformat(), 'notify': event.notify,
            'logon_type': event.logon_type}


@administrator
@require_GET
def notifications(request):
    latest = ServerAccessEvent.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    raw = request.GET.get('after')
    if raw is None:
        return JsonResponse({'cursor': latest, 'events': [], 'more': False})
    if not re.fullmatch(r'[0-9]{1,19}', raw) or int(raw) > MAX_RECORD_ID:
        return error('invalid_cursor')
    cursor = int(raw)
    if cursor > latest:
        return JsonResponse({'cursor': latest, 'events': [], 'more': False})
    events = list(ServerAccessEvent.objects.filter(pk__gt=cursor).select_related('source').order_by('pk')[:100])
    return JsonResponse({'cursor': events[-1].pk if events else cursor,
                         'events': [serialize(event) for event in events], 'more': len(events) == 100})


@administrator
@require_GET
def history(request):
    records = ServerAccessEvent.objects.select_related('source').order_by('-occurred_at', '-pk')
    selected = request.GET.get('server', '')
    if selected:
        records = records.filter(source__name=selected)
    return render(request, 'server_access.html', {
        'records': Paginator(records, 50).get_page(request.GET.get('page')),
        'sources': ServerAccessSource.objects.all(), 'selected_server': selected,
    })
