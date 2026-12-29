"""Provision a source-bound append-only credential without printing it."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from panel.models import ServerAccessSource


class Command(BaseCommand):
    help = 'Provision one Windows collector; secret stays in private DATA_DIR configuration.'

    def add_arguments(self, parser):
        parser.add_argument('--server', required=True)
        parser.add_argument('--address', required=True)
        parser.add_argument('--endpoint', default='https://localhost:9443/api/server-access/ingest/')

    def handle(self, *args, **options):
        name = options['server'].upper()
        try:
            address = str(ipaddress.ip_address(options['address']))
            if not ipaddress.ip_address(address).is_private:
                raise ValueError
        except ValueError:
            raise CommandError('Source must use its approved internal IP address')
        if not re.fullmatch(r'[A-Z0-9_-]{1,64}', name):
            raise CommandError('Invalid server name')
        url = urlsplit(options['endpoint'])
        if url.scheme != 'https' or not url.hostname or url.path != '/api/server-access/ingest/' or url.query or url.fragment or url.username or url.password:
            raise CommandError('Collector endpoint must be the approved internal HTTPS endpoint')
        directory = Path(settings.DATA_DIR) / 'private/server-access'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
        output = directory / (name + '.json')
        if output.is_symlink():
            raise CommandError('Refusing symlink configuration')
        with transaction.atomic():
            source, _ = ServerAccessSource.objects.get_or_create(name=name)
            if output.exists():
                config = json.loads(output.read_text())
                if not source.enabled or source.allowed_ip != address or hashlib.sha256(config['token'].encode()).hexdigest() != source.token_hash:
                    raise CommandError('Existing credential differs; review required, no automatic rotation')
                self.stdout.write('Collector already configured; secret not displayed.')
                return
            if source.token_hash:
                raise CommandError('Existing source credential has no file; review required, no automatic rotation')
            token = secrets.token_urlsafe(32)
            config = {'source': name, 'endpoint': options['endpoint'], 'allowed_ip': address, 'token': token}
            fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(fd, 'w') as stream:
                    json.dump(config, stream)
                source.allowed_ip = address
                source.token_hash = hashlib.sha256(token.encode()).hexdigest()
                source.enabled = True
                source.save(update_fields=['allowed_ip', 'token_hash', 'enabled'])
            except BaseException:
                output.unlink(missing_ok=True)
                raise
        self.stdout.write('Collector configured. Private configuration is in DATA_DIR/private/server-access; secret not displayed.')
