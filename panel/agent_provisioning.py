"""One-copy provisioning: URL, token, and the public CA verified by the host."""
import base64
import hashlib
import json
import os
import ssl

from django.conf import settings


def installation_code(url, token):
    ca = b''
    if os.getenv('CADDY_CONFIG') != 'Caddyfile.public' and not settings.LOCAL_TEST_MODE:
        path = settings.DATA_DIR / 'agent-ca.crt'
        if path.is_file():
            ca = ssl.PEM_cert_to_DER_cert(path.read_text(encoding='ascii'))
    payload = {'url': url, 'token': token, 'ca': base64.b64encode(ca).decode('ascii')}
    code = 'NEXO1.' + base64.b64encode(json.dumps(payload, separators=(',', ':')).encode()).decode('ascii')
    fingerprint = hashlib.sha256(ca).hexdigest().upper() if ca else ''
    return code, ':'.join(fingerprint[i:i+2] for i in range(0, len(fingerprint), 2))
