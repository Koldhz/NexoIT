import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv('DEBUG', 'false').lower() == 'true'
LOCAL_TEST_MODE = os.getenv('NEXOIT_LOCAL_TEST', 'false').lower() == 'true'
SECRET_KEY = os.getenv('SECRET_KEY', '')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'development-only-never-use-in-production'
    else:
        raise ImproperlyConfigured('Defina SECRET_KEY com pelo menos 50 caracteres aleatórios.')
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured('SECRET_KEY precisa ter pelo menos 50 caracteres.')
ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')
if LOCAL_TEST_MODE:
    ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
REQUIRE_ADMIN_MFA = not DEBUG and not LOCAL_TEST_MODE
CSRF_TRUSTED_ORIGINS = [origin.strip() for origin in os.getenv('CSRF_TRUSTED_ORIGINS', 'https://localhost:9443').split(',') if origin.strip()]
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'panel']
MIDDLEWARE = ['panel.middleware.TrustedProxyHeaders', 'django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware', 'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware', 'django.contrib.auth.middleware.AuthenticationMiddleware', 'django.contrib.messages.middleware.MessageMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware', 'panel.middleware.SecurityHeaders']
MIDDLEWARE.append('panel.nexo_mfa.MFAMiddleware')
MIDDLEWARE.append('panel.middleware.ProtectRestoreUpload')
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'DIRS': [BASE_DIR / 'templates'], 'APP_DIRS': True, 'OPTIONS': {'context_processors': ['django.template.context_processors.request', 'django.contrib.auth.context_processors.auth', 'django.contrib.messages.context_processors.messages', 'panel.context_processors.branding']}}]
WSGI_APPLICATION = 'config.wsgi.application'
DATA_DIR = Path(os.getenv('DATA_DIR', str(BASE_DIR / 'data')))
DATA_DIR.mkdir(parents=True, exist_ok=True)
# Uploads maiores (restauração) usam o volume persistente em vez do tmpfs de 64 MiB.
FILE_UPLOAD_TEMP_DIR = str(DATA_DIR / 'upload-tmp')
Path(FILE_UPLOAD_TEMP_DIR).mkdir(mode=0o700, exist_ok=True)
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': DATA_DIR / 'nexoit.sqlite3', 'OPTIONS': {'timeout': 20, 'transaction_mode': 'IMMEDIATE'}}}
AUTH_PASSWORD_VALIDATORS = [{'NAME': 'panel.password_policy.InstallPasswordValidator'}, {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'}, {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}}, {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'}, {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'}]
LANGUAGE_CODE = 'pt-br'
TIME_ZONE = os.getenv('TIME_ZONE', 'America/Sao_Paulo')
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
SESSION_COOKIE_NAME = 'nexoit_session'
CSRF_COOKIE_NAME = 'nexoit_csrf'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG and not LOCAL_TEST_MODE
CSRF_COOKIE_SECURE = not DEBUG and not LOCAL_TEST_MODE
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 28800
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SECURE_SSL_REDIRECT = not DEBUG and not LOCAL_TEST_MODE
SECURE_PROXY_SSL_HEADER = None if LOCAL_TEST_MODE else ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_HSTS_SECONDS = 31536000 if not DEBUG and not LOCAL_TEST_MODE else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0 and os.getenv('NEXOIT_HSTS_INCLUDE_SUBDOMAINS', '').lower() == 'true'
SECURE_HSTS_PRELOAD = SECURE_HSTS_INCLUDE_SUBDOMAINS and os.getenv('NEXOIT_HSTS_PRELOAD', '').lower() == 'true'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
def integration_env(name, default=''):
    return default if LOCAL_TEST_MODE else os.getenv(name, default)

OSTICKET_HOST = integration_env('OSTICKET_DB_HOST')
OSTICKET_PORT = int(integration_env('OSTICKET_DB_PORT', '3306'))
OSTICKET_NAME = integration_env('OSTICKET_DB_NAME')
OSTICKET_USER = integration_env('OSTICKET_DB_USER')
OSTICKET_PASSWORD = integration_env('OSTICKET_DB_PASSWORD')
OSTICKET_PREFIX = integration_env('OSTICKET_DB_PREFIX', 'ost_')
OSTICKET_TLS_CA = integration_env('OSTICKET_DB_TLS_CA')
OSTICKET_TIME_ZONE = integration_env('OSTICKET_DB_TIME_ZONE', TIME_ZONE)
OSTICKET_URL = integration_env('OSTICKET_URL')
OSTICKET_SLA_URL = integration_env('OSTICKET_SLA_URL')
OSTICKET_SLA_TOKEN = integration_env('OSTICKET_SLA_TOKEN')
KUMA_STATUS_URL = integration_env('KUMA_STATUS_URL')
KUMA_HEARTBEAT_URL = integration_env('KUMA_HEARTBEAT_URL')
KUMA_ADMIN_URL = integration_env('KUMA_ADMIN_URL')

# Only these exact proxy addresses may assert the collector client IP.
from ipaddress import ip_address as _access_ip_address
SERVER_ACCESS_PROXY_IPS = [str(_access_ip_address(value.strip())) for value in
    integration_env('SERVER_ACCESS_PROXY_IPS').split(',') if value.strip()]

# Enabled only for the dedicated Docker Compose proxy, never for local desktop mode.
NEXOIT_TRUST_CADDY = not LOCAL_TEST_MODE and os.getenv('NEXOIT_TRUST_CADDY', 'false').lower() == 'true'
