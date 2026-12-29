"""HTTP security boundary: trust forwarding headers only from the real proxy."""
import socket
import time
from functools import lru_cache
from ipaddress import ip_address
from django.conf import settings


LOOPBACK_ADDRESSES = ('127.0.0.1', '::1')


def canonical_ip(value):
    try:
        address = ip_address(value)
        # Treat IPv4-mapped IPv6 consistently with IPv4.
        return str(address.ipv4_mapped or address) if address.version == 6 else str(address)
    except (ValueError, TypeError):
        return None


@lru_cache(maxsize=2)
def caddy_addresses(window):
    # The service name is fixed in Compose. Re-resolve periodically after recreation.
    try:
        entries = socket.getaddrinfo('proxy', None, type=socket.SOCK_STREAM)
        return frozenset(address for row in entries if (address := canonical_ip(row[4][0])))
    except OSError:
        return frozenset()


def is_trusted_proxy(peer):
    if not peer:
        return False
    configured = {canonical_ip(value) for value in settings.SERVER_ACCESS_PROXY_IPS}
    if peer in configured:
        return True
    if peer in LOOPBACK_ADDRESSES:
        return False
    return settings.NEXOIT_TRUST_CADDY and peer in caddy_addresses(int(time.monotonic() // 5))


class TrustedProxyHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        peer = canonical_ip(request.META.get('REMOTE_ADDR'))
        # Caddy overwrites X-Real-IP and X-Forwarded-Proto; never trust browser-supplied values.
        trusted = is_trusted_proxy(peer)
        forwarded = canonical_ip(request.META.get('HTTP_X_REAL_IP')) if trusted else None
        request.nexoit_client_ip = forwarded or peer or 'unknown'
        if not trusted:
            request.META.pop('HTTP_X_REAL_IP', None)
            # The in-container healthcheck is the only direct HTTP loopback exception.
            if not (request.path == '/health/' and peer in LOOPBACK_ADDRESSES):
                request.META.pop('HTTP_X_FORWARDED_PROTO', None)
        elif request.META.get('HTTP_X_FORWARDED_PROTO') not in ('http', 'https'):
            request.META.pop('HTTP_X_FORWARDED_PROTO', None)
        return self.get_response(request)


class SecurityHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        response['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        response['Referrer-Policy'] = 'same-origin'
        response['Cache-Control'] = 'no-store'
        return response


class ProtectRestoreUpload:
    """Reject unauthorized large restore uploads before CSRF parses multipart data."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == 'POST' and request.path_info == '/backups/restaurar/':
            # This runs after auth and MFA middleware, before any process_view hook.
            from django.contrib.auth.views import redirect_to_login
            from django.http import HttpResponseForbidden
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
            if not request.user.is_superuser:
                return HttpResponseForbidden('Acesso restrito ao administrador.')
            if not settings.LOCAL_TEST_MODE and not request.is_secure():
                return HttpResponseForbidden('HTTPS obrigatório.')
        return self.get_response(request)
