"""A senha de instalação é pública de propósito e nunca pode ser uma senha de conta."""
from django.core.exceptions import ValidationError

INSTALL_PASSWORD = 'NexoIT@Inicio2026'

class InstallPasswordValidator:
    def validate(self, password, user=None):
        # O Django usa este validador no primeiro acesso, alteração e criação de senhas.
        if password == INSTALL_PASSWORD:
            raise ValidationError('Escolha uma senha diferente da senha padrão de instalação.', code='install_password')
    def get_help_text(self):
        return 'Não use a senha pública de instalação como senha da sua conta.'
