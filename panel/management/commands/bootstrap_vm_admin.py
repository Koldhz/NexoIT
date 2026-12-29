import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from panel.models import AuditEvent


class Command(BaseCommand):
    help = 'Cria o primeiro administrador da VM, com senha aleatória exclusiva.'

    def handle(self, *args, **options):
        if settings.DEBUG or settings.LOCAL_TEST_MODE:
            raise CommandError('Este comando exige a configuração HTTPS da VM.')

        # Nunca altera uma conta existente, nem eleva usuários em uma reinstalação.
        User = get_user_model()
        with transaction.atomic():
            if User.objects.exists():
                if not User.objects.filter(is_superuser=True, is_active=True).exists():
                    raise CommandError('Já há usuários, mas nenhum administrador ativo. Revise as contas manualmente.')
                self.stdout.write('Administrador existente: contas e senhas preservadas.')
                return
            user = User(username='admin', is_staff=True, is_superuser=True)
            password = secrets.token_urlsafe(24) + '!aA1'
            validate_password(password, user)
            user.set_password(password)
            user.save()
            AuditEvent.objects.create(actor=user, action='Administrador inicial da VM criado')

        # A senha é exibida só na sessão do instalador, não em arquivos ou logs do serviço.
        self.stdout.write('Usuário: admin')
        self.stdout.write(f'Senha inicial exclusiva: {password}')
        self.stdout.write('Guarde a senha em local seguro e configure o MFA no primeiro login.')
