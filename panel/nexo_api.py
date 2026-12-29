"""Versioned, scoped read-only service API. Dedicated bearer tokens, never session cookies."""
import hashlib
import re
from functools import wraps

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import IntegrationToken, InventoryDevice, Equipment
from .nexo_workflows import operational_metrics


def scoped(scope):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.is_secure():
                return JsonResponse({'error': 'https_required'}, status=400)
            auth = request.headers.get('Authorization', '')
            if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', auth):
                return JsonResponse({'error': 'unauthorized'}, status=401)
            digest = hashlib.sha256(auth[7:].encode()).hexdigest()
            token = IntegrationToken.objects.filter(digest=digest, active=True, expires_at__gt=timezone.now()).first()
            if not token:
                return JsonResponse({'error': 'unauthorized'}, status=401)
            if scope not in token.scopes:
                return JsonResponse({'error': 'insufficient_scope'}, status=403)
            return view(request, *args, **kwargs)
        return wrapped
    return decorator


@require_GET
@scoped('read:summary')
def summary(request):
    return JsonResponse({'version': 1, 'generated_at': timezone.now().isoformat(), 'metrics': dict(operational_metrics())})


def page(request, queryset, fields):
    try:
        after = int(request.GET.get('after', '0'))
        limit = int(request.GET.get('limit', '50'))
        if not 0 <= after < 2**63 or not 1 <= limit <= 100:
            raise ValueError
    except (ValueError, OverflowError):
        return JsonResponse({'error': 'invalid_pagination'}, status=400)
    rows = list(queryset.filter(pk__gt=after).order_by('pk').values(*fields)[:limit + 1])
    more = len(rows) > limit
    rows = rows[:limit]
    return JsonResponse({'version': 1, 'items': rows, 'next_after': rows[-1]['id'] if more else None})


@require_GET
@scoped('read:assets')
def assets(request):
    return page(request, Equipment.objects.all(), ('id', 'kind', 'description', 'quantity', 'state', 'asset_tag', 'warranty_until'))


@require_GET
@scoped('read:devices')
def devices(request):
    # No credentials, employee information or full hardware JSON.
    return page(request, InventoryDevice.objects.all(), ('id', 'name', 'active', 'last_seen'))
