"""One-time local-only first administrator setup, in the user's browser."""
from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from .models import AuditEvent
from .password_policy import INSTALL_PASSWORD


def available(request):
    # A configuração inicial só existe no computador da instalação, enquanto não há contas.
    return settings.LOCAL_TEST_MODE and request.META.get('REMOTE_ADDR') in {'127.0.0.1', '::1'} and not get_user_model().objects.exists()


class SetupForm(forms.Form):
    setup_password = forms.CharField(label='Senha padrão de instalação', max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'off'}))
    password = forms.CharField(label='Nova senha', min_length=12, max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    confirm = forms.CharField(label='Confirme a senha', max_length=128, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def clean_setup_password(self):
        # A credencial pública só libera a criação de uma senha particular; nunca vira uma conta.
        value = self.cleaned_data['setup_password']
        if value != INSTALL_PASSWORD:
            raise forms.ValidationError('Senha de instalação incorreta.')
        return value

    def clean(self):
        data = super().clean()
        password = data.get('password')
        if password and data.get('confirm') and password != data['confirm']:
            self.add_error('confirm', 'As senhas não coincidem.')
        if password:
            try:
                validate_password(password, get_user_model()(username='admin'))
            except ValidationError as exc:
                self.add_error('password', exc)
        return data


@require_http_methods(['GET', 'POST'])
def setup(request):
    if not available(request):
        raise Http404
    form = SetupForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        # Conferimos novamente dentro da transação para impedir dois primeiros acessos simultâneos.
        with transaction.atomic():
            if not available(request):
                raise Http404
            user = get_user_model().objects.create_superuser(username='admin', password=form.cleaned_data['password'])
            AuditEvent.objects.create(actor=user, action='Administrador local criado')
        login(request, user, backend='django.contrib.auth.backends.ModelBackend')
        return redirect('dashboard')
    return render(request, 'nexo_setup.html', {'form': form, 'install_password': INSTALL_PASSWORD})
