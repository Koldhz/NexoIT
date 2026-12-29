"""Administrative provisioning: secrets are shown once and only digests are persisted."""
import hashlib
import secrets
from datetime import timedelta

from django import forms
from django.contrib import messages
from ipaddress import ip_address
from urllib.parse import urlsplit
from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .agent_provisioning import installation_code
from .models import IntegrationToken, InventoryDevice, SyncState
from .views import administrator, log


SCOPES = [('read:summary', 'Indicadores agregados'), ('read:assets', 'Ativos'), ('read:devices', 'Dispositivos')]


class CredentialForm(forms.Form):
    name = forms.CharField(label='Identificação', max_length=100)
    scopes = forms.MultipleChoiceField(label='Permissões de leitura', choices=SCOPES, widget=forms.CheckboxSelectMultiple)
    days = forms.IntegerField(label='Validade (dias)', min_value=1, max_value=90, initial=30)


class DeviceForm(forms.Form):
    name = forms.CharField(label='Nome do computador ou dispositivo', max_length=120, widget=forms.TextInput(attrs={'placeholder':'Ex.: PC-FINANCEIRO-01'}), help_text='Escolha um nome que facilite identificar a máquina no inventário.')


@administrator
def integrations(request):
    from .connector_config import effective
    return render(request, 'nexo_integrations.html', {'tokens': IntegrationToken.objects.order_by('name')[:200],
        'devices': InventoryDevice.objects.order_by('name')[:200], 'now': timezone.now(),
        'local_mode': settings.LOCAL_TEST_MODE, 'services': [
            ('osTicket', 'osticket', bool(effective('osticket')['OSTICKET_HOST']), SyncState.objects.filter(key='osticket').first()),
            ('Uptime Kuma', 'monitoring', bool(effective('monitoring')['KUMA_STATUS_URL']), SyncState.objects.filter(key='monitoring').first()),
            ('Backup em nuvem', 'backup', bool(effective('backup')), SyncState.objects.filter(key='backup-copy').first()),
        ]})


@administrator
def download_agent(request, platform=None):
    """Entrega o coletor genérico do próprio NexoIT, sem credenciais da instalação."""
    if platform:
        files = {'windows':('windows','NexoIT-Agent-Setup.exe'), 'linux':('linux','nexoit-agent_1.0.6_all.deb')}
        if platform not in files:
            from django.http import Http404
            raise Http404
        folder, filename = files[platform]
        return FileResponse((settings.BASE_DIR/'agents'/folder/filename).open('rb'), as_attachment=True,
                            filename=filename, content_type='application/octet-stream')
    return FileResponse((settings.BASE_DIR / 'scripts' / 'inventory_agent.py').open('rb'),
                        as_attachment=True, filename='inventory_agent.py', content_type='text/x-python')


@administrator
@require_http_methods(['GET', 'POST'])
def create_credential(request, kind='api', pk=None):
    is_api = kind == 'api'
    model = IntegrationToken if is_api else InventoryDevice
    existing = get_object_or_404(model, pk=pk) if pk is not None else None
    form_class = CredentialForm if is_api else DeviceForm
    initial = {'name': existing.name} if existing else {}
    if existing and is_api:
        initial['scopes'] = existing.scopes
    form = form_class(request.POST if request.method == 'POST' else None, initial=initial)
    if existing:
        form.fields['name'].disabled = True
    if request.method == 'POST' and form.is_valid():
        name = form.cleaned_data['name'].strip()
        if any(ord(c) < 32 for c in name):
            form.add_error('name', 'Identificação inválida.')
        else:
            with transaction.atomic():
                if not existing and model.objects.filter(name=name).exists():
                    form.add_error('name', 'Já existe. Use a ação Gerar novo token na lista.')
                else:
                    token = secrets.token_urlsafe(32)
                    digest = hashlib.sha256(token.encode()).hexdigest()
                    if is_api:
                        defaults = {'digest': digest, 'active': True, 'scopes': form.cleaned_data['scopes'],
                            'expires_at': timezone.now()+timedelta(days=form.cleaned_data['days'])}
                    else:
                        defaults = {'token_hash': digest, 'active': True}
                    if existing:
                        model.objects.filter(pk=existing.pk).update(**defaults)
                    else:
                        model.objects.create(name=name, **defaults)
                    log(request, 'Credencial de integração emitida' if is_api else 'Credencial de dispositivo emitida', name)
                    try:
                        ip_address(urlsplit(request.build_absolute_uri('/')).hostname)
                        local_certificate = True
                    except ValueError:
                        local_certificate = False
                    code, fingerprint = ('', '') if is_api else installation_code(request.build_absolute_uri('/').rstrip('/'), token)
                    return render(request, 'nexo_token_created.html', {'token': token, 'name': name, 'is_api': is_api, 'panel_url':request.build_absolute_uri('/').rstrip('/'), 'secure_access':request.is_secure(), 'local_certificate':local_certificate, 'installation_code':code, 'ca_fingerprint':fingerprint})
    if is_api:
        title = 'Rotacionar credencial' if existing else 'Nova credencial API'
        description = 'A nova credencial invalida imediatamente o token anterior.' if existing else 'Crie uma credencial exclusiva para consultar a API.'
    else:
        title = 'Gerar novo token do agente' if existing else 'Cadastrar dispositivo e gerar token'
        description = ('O token anterior deixará de funcionar. Atualize o instalador neste dispositivo com o novo token.'
                       if existing else 'Informe o nome do computador. O NexoIT criará automaticamente o token exclusivo do agente.')
    return render(request, 'form.html', {'form':form, 'title':title, 'description':description,
                                         'submit_label':'Gerar novo token' if existing else 'Gerar token', 'back':'integrations'})


@administrator
@require_POST
def revoke(request, kind, pk):
    model = IntegrationToken if kind == 'api' else InventoryDevice
    with transaction.atomic():
        item = get_object_or_404(model, pk=pk)
        model.objects.filter(pk=pk).update(active=False)
        log(request, 'Credencial revogada', f'{kind}: {item.name}')
    return redirect('integrations')


@administrator
@require_POST
def delete_device(request, pk, back='devices'):
    # Excluir o registro também invalida o token. O inventário manual é independente.
    with transaction.atomic():
        device = get_object_or_404(InventoryDevice, pk=pk)
        name = device.name
        device.delete()
        log(request, 'Dispositivo excluído', name)
    messages.success(request, f'Dispositivo {name} excluído; token invalidado.')
    return redirect(back)
