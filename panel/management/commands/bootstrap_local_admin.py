from getpass import getpass
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from panel.models import AuditEvent


class Command(BaseCommand):
    help = 'Cria o primeiro administrador local com uma senha escolhida pelo operador.'

    def handle(self, *args, **opts):
        if not settings.LOCAL_TEST_MODE:
            raise CommandError('Este comando é exclusivo do teste local.')
        users = get_user_model().objects
        if users.filter(is_superuser=True, is_active=True).exists():
            self.stdout.write('Administrador local já existe.')
            return
        username = 'admin'
        if users.filter(username=username).exists():
            raise CommandError('O nome admin já existe. Crie uma conta com createsuperuser; nenhuma conta foi elevada.')
        self.stdout.write('Primeiro acesso: usuário admin. Escolha uma senha forte de pelo menos 12 caracteres.')
        user = get_user_model()(username=username, is_superuser=True, is_staff=True)
        for _ in range(5):
            password = getpass('Senha: ')
            confirmation = getpass('Confirme: ')
            if password != confirmation:
                self.stdout.write('As senhas não coincidem.')
                continue
            try:
                validate_password(password, user)
            except ValidationError as exc:
                self.stdout.write(' '.join(exc.messages))
                continue
            with transaction.atomic():
                if users.filter(is_superuser=True, is_active=True).exists() or users.filter(username=username).exists():
                    raise CommandError('A conta mudou durante a configuração. Reinicie o inicializador.')
                user.set_password(password)
                user.save()
                AuditEvent.objects.create(actor=user, action='Administrador local criado')
            self.stdout.write('Conta criada.')
            return
        raise CommandError('Não foi possível criar uma senha válida.')
