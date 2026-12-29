from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from panel.models import MFAProfile, AuditEvent


class Command(BaseCommand):
    help = 'Recuperação presencial pelo administrador do host: revoga o MFA para novo cadastro.'

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--confirm', action='store_true')

    def handle(self, *args, **options):
        if not options['confirm']:
            raise CommandError('Confirme explicitamente com --confirm após verificar a identidade.')
        user = get_user_model().objects.filter(username=options['username']).first()
        if user is None:
            raise CommandError('Conta inexistente.')
        with transaction.atomic():
            MFAProfile.objects.filter(user=user).delete()
            # Revoke even password-only sessions issued before MFA enrollment.
            for session in Session.objects.iterator():
                decoded = session.get_decoded()
                pending = decoded.get('nexoit_pending_mfa', {})
                if str(decoded.get('_auth_user_id')) == str(user.pk) or pending.get('user') == user.pk:
                    session.delete()
            AuditEvent.objects.create(action='MFA redefinido pelo administrador do host', detail=f'Conta ID {user.pk}')
        self.stdout.write('MFA revogado. Oriente o usuário a cadastrar novamente.')
