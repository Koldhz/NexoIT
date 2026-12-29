"""TOTP (RFC 6238 / RFC 4226), encrypted secrets, single-use recovery, session gate."""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import subprocess
from datetime import timedelta
from urllib.parse import quote, urlencode

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import MFAProfile, LoginAttempt, AuditEvent
from .qr_render import render_sensitive_png

VERIFIED = 'nexoit_mfa_version'
PENDING = 'nexoit_pending_mfa'
ENROLL = 'nexoit_mfa_enrollment'


def enrollment_qr(user, secret):
    # O URI existe apenas na memória e no QR servido pela sessão autenticada.
    account = quote(user.get_username(), safe='')
    params = urlencode({'secret': secret, 'issuer': 'NexoIT', 'algorithm': 'SHA1', 'digits': 6, 'period': 30})
    uri = f'otpauth://totp/NexoIT:{account}?{params}'
    if len(uri) > 512:
        uri = f'otpauth://totp/NexoIT:conta-{user.pk}?{params}'
    try:
        return base64.b64encode(render_sensitive_png(uri)).decode('ascii')
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        # A chave manual continua disponível se o encoder local estiver indisponível.
        return ''


def cipher():
    material = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'NexoIT MFA encryption v1').derive(settings.SECRET_KEY.encode('utf-8'))
    return Fernet(base64.urlsafe_b64encode(material))


def hotp(secret, counter, digits=6):
    # RFC 4226 dynamic truncation; RFC 6238 derives the counter from Unix time.
    digest = hmac.new(secret, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return str((int.from_bytes(digest[offset:offset+4], 'big') & 0x7fffffff) % 10**digits).zfill(digits)


def step():
    return int(timezone.now().timestamp()) // 30


def match_counter(secret, code, last=-1):
    if not re.fullmatch(r'[0-9]{6}', code):
        return None
    current = step()
    for counter in range(max(0, current-1), current+2):
        if counter > last and hmac.compare_digest(hotp(secret, counter), code):
            return counter
    return None


def recovery_digest(code):
    return hashlib.sha256(code.upper().encode('ascii')).hexdigest()


def attempt(user_id, purpose):
    # Persistent per-account counters; restarting a browser cannot reset them.
    key = hmac.new(settings.SECRET_KEY.encode(), f'nexoit-mfa:{purpose}:{user_id}'.encode(), hashlib.sha256).hexdigest()
    now = timezone.now()
    with transaction.atomic():
        row, _ = LoginAttempt.objects.get_or_create(key=key, defaults={'kind': 'mfa'})
        if row.window_start <= now-timedelta(minutes=15):
            row.window_start, row.failures = now, 0
        if row.failures >= 8:
            return False
        row.failures += 1
        row.save(update_fields=['window_start', 'failures'])
    return True


def begin_challenge(request, user):
    profile = MFAProfile.objects.filter(user=user).first()
    if not profile:
        return False
    request.session.flush()
    request.session[PENDING] = {'user': user.pk, 'auth_hash': user.get_session_auth_hash(), 'version': profile.version,
                                'deadline': int(timezone.now().timestamp())+300, 'backend': user.backend}
    return True


def pending_user(request):
    data = request.session.get(PENDING, {})
    if not data or data.get('deadline', 0) <= int(timezone.now().timestamp()):
        request.session.pop(PENDING, None)
        return None, None
    user = get_user_model().objects.filter(pk=data.get('user'), is_active=True).first()
    if not user or not hmac.compare_digest(user.get_session_auth_hash(), data.get('auth_hash', '')):
        request.session.pop(PENDING, None)
        return None, None
    return user, data


@require_http_methods(['GET', 'POST'])
def challenge(request):
    # Cancelar revoga o desafio pendente; voltar pelo navegador não permite reutilizá-lo.
    if request.method == 'POST' and request.POST.get('action') == 'cancel':
        if PENDING in request.session:
            request.session.pop(PENDING, None)
            request.session.cycle_key()
        return redirect('login')
    user, data = pending_user(request)
    if not user:
        return redirect('login')
    error = ''
    if request.method == 'POST':
        code = request.POST.get('code', '').strip()[:64]
        if not attempt(user.pk, 'login'):
            error = 'Muitas tentativas. Aguarde 15 minutos.'
        else:
            valid = False
            recovery = False
            with transaction.atomic():
                profile = MFAProfile.objects.filter(user=user, version=data['version']).first()
                if profile:
                    try:
                        secret = cipher().decrypt(profile.encrypted_secret.encode())
                        counter = match_counter(secret, code, profile.last_counter)
                        if counter is not None:
                            profile.last_counter = counter
                            valid = True
                        elif re.fullmatch(r'[0-9A-Fa-f]{32}', code):
                            digest = recovery_digest(code)
                            if digest in profile.recovery_hashes:
                                profile.recovery_hashes = [item for item in profile.recovery_hashes if item != digest]
                                valid = recovery = True
                        if valid:
                            profile.save(update_fields=['last_counter', 'recovery_hashes'])
                        if recovery:
                            AuditEvent.objects.create(actor=user, action='Código de recuperação MFA utilizado')
                    except InvalidToken:
                        valid = False
            if valid:
                request.session.pop(PENDING, None)
                login(request, user, backend=data['backend'])
                request.session[VERIFIED] = data['version']
                from .views import login_key
                LoginAttempt.objects.filter(key=login_key('user', user.get_username().strip().casefold())).delete()
                AuditEvent.objects.create(actor=user, action='Login realizado com MFA')
                return redirect('dashboard')
            error = 'Código inválido, expirado ou já utilizado.'
    return render(request, 'nexo_mfa_challenge.html', {'error': error})


@login_required
@require_http_methods(['GET', 'POST'])
def settings_view(request):
    profile = MFAProfile.objects.filter(user=request.user).first()
    if profile:
        return render(request, 'nexo_mfa_setup.html', {'enabled': True, 'remaining': len(profile.recovery_hashes)})
    now = int(timezone.now().timestamp())
    pending = request.session.get(ENROLL, {})
    if pending.get('deadline', 0) <= now or pending.get('user') != request.user.pk:
        pending = {'user': request.user.pk, 'deadline': now+600, 'secret': cipher().encrypt(secrets.token_bytes(20)).decode()}
        request.session[ENROLL] = pending
    try:
        secret = cipher().decrypt(pending['secret'].encode())
    except InvalidToken:
        request.session.pop(ENROLL, None)
        return redirect('mfa_settings')
    error = ''
    if request.method == 'POST':
        if not attempt(request.user.pk, 'setup'):
            error = 'Muitas tentativas. Aguarde 15 minutos.'
        else:
            counter = match_counter(secret, request.POST.get('code', '').strip()[:64])
            if not request.user.check_password(request.POST.get('password', '')) or counter is None:
                error = 'Senha ou código inválido.'
            else:
                codes = [secrets.token_hex(16).upper() for _ in range(8)]
                version = secrets.token_hex(16)
                with transaction.atomic():
                    profile, created = MFAProfile.objects.get_or_create(user=request.user, defaults={
                        'encrypted_secret': pending['secret'], 'recovery_hashes': [recovery_digest(c) for c in codes],
                        'last_counter': counter, 'version': version})
                    if not created:
                        return redirect('mfa_settings')
                    AuditEvent.objects.create(actor=request.user, action='MFA configurado')
                request.session.pop(ENROLL, None)
                request.session.cycle_key()
                request.session[VERIFIED] = version
                return render(request, 'nexo_mfa_recovery.html', {'codes': codes, 'mfa_overlay': True})
    manual_key = base64.b32encode(secret).decode()
    return render(request, 'nexo_mfa_setup.html', {
        'secret': manual_key, 'qr_png': enrollment_qr(request.user, manual_key),
        'error': error, 'mfa_overlay': True,
        'mfa_required': settings.REQUIRE_ADMIN_MFA and request.user.is_superuser,
    })


class MFAMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            version = MFAProfile.objects.filter(user=request.user).values_list('version', flat=True).first()
            verified = request.session.get(VERIFIED)
            if version != verified:
                logout(request)
                return redirect('login')
            if not version and settings.REQUIRE_ADMIN_MFA and request.user.is_superuser:
                if request.path not in {reverse('mfa_settings'), reverse('logout')}:
                    return redirect('mfa_settings')
        return self.get_response(request)
