"""Simple connector forms. Network access occurs only in the worker after explicit save."""
import re
import os
from contextlib import nullcontext
from django.utils import timezone
from .backup_files import backup_lock
import shutil
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST
from .connector_config import effective, saved, save
from .models import BackupJob, SyncState, Ticket
from .views import administrator, log
from .cloud_backup import BACKENDS, parse_account, import_account

def validated_url(value):
    # Permitimos endereços internos, mas não credenciais embutidas ou URLs com parâmetros.
    if not value:
        return ''
    url = urlsplit(value)
    if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.fragment or url.query:
        raise forms.ValidationError('Use um endereço HTTP ou HTTPS sem credenciais, parâmetros ou fragmentos.')
    return value.rstrip('/')

class TicketConnector(forms.Form):
    enabled = forms.BooleanField(label='Ativar sincronização', required=False, initial=True)
    OSTICKET_URL = forms.URLField(label='Endereço do osTicket', assume_scheme='https', required=False, help_text='Ex.: https://suporte.empresa.com.br (sem /scp).')
    OSTICKET_HOST = forms.CharField(label='Servidor MySQL / MariaDB', required=False, max_length=255)
    OSTICKET_PORT = forms.IntegerField(label='Porta', initial=3306, min_value=1, max_value=65535, required=False)
    OSTICKET_NAME = forms.CharField(label='Nome do banco', required=False, max_length=128)
    OSTICKET_USER = forms.CharField(label='Usuário somente leitura', required=False, max_length=128)
    OSTICKET_PASSWORD = forms.CharField(label='Senha do banco', widget=forms.PasswordInput, required=False, max_length=500, help_text='Deixe vazio para manter a senha existente.')
    OSTICKET_PREFIX = forms.CharField(label='Prefixo das tabelas', initial='ost_', required=False, max_length=60)
    OSTICKET_TIME_ZONE = forms.CharField(label='Fuso do banco', initial='America/Sao_Paulo', required=False, max_length=80)
    OSTICKET_TLS_CA = forms.CharField(label='Certificado CA (opcional)', required=False, max_length=500, help_text='Caminho no servidor NexoIT; recomendado se o banco está em outro servidor.')
    OSTICKET_SLA_URL = forms.URLField(label='Endpoint complementar de SLA (opcional)', assume_scheme='https', required=False, help_text='Somente para instalações com o conector complementar. Sem ele, os prazos ficam sem confirmação.')
    OSTICKET_SLA_TOKEN = forms.CharField(label='Token complementar (opcional)', required=False, widget=forms.PasswordInput, max_length=400)
    def clean(self):
        d = super().clean()
        for key in ('OSTICKET_URL', 'OSTICKET_SLA_URL'):
            if d.get(key):
                try:
                    d[key] = validated_url(d[key])
                except forms.ValidationError as e:
                    self.add_error(key, e)
        if d.get('enabled'):
            for key in ('OSTICKET_URL', 'OSTICKET_HOST', 'OSTICKET_PORT', 'OSTICKET_NAME', 'OSTICKET_USER', 'OSTICKET_PREFIX', 'OSTICKET_TIME_ZONE'):
                if not d.get(key):
                    self.add_error(key, 'Informe este campo.')
            if d.get('OSTICKET_PREFIX') and not re.fullmatch(r'[A-Za-z0-9_]+', d['OSTICKET_PREFIX']):
                self.add_error('OSTICKET_PREFIX', 'Use letras, números e sublinhado.')
            try:
                ZoneInfo(d.get('OSTICKET_TIME_ZONE') or 'UTC')
            except (ValueError, ZoneInfoNotFoundError):
                self.add_error('OSTICKET_TIME_ZONE', 'Fuso inválido.')
            if d.get('OSTICKET_TLS_CA') and not Path(d['OSTICKET_TLS_CA']).is_file():
                self.add_error('OSTICKET_TLS_CA', 'Arquivo CA não encontrado no servidor.')
        return d

class KumaConnector(forms.Form):
    enabled = forms.BooleanField(label='Ativar sincronização', required=False, initial=True)
    page = forms.URLField(label='Link da página de status', assume_scheme='https', required=False,
                          help_text='No Uptime Kuma: Páginas de status > criar página > copiar link. Ex.: http://192.168.1.10:3001/status/ti')
    def clean_page(self):
        value = validated_url(self.cleaned_data['page'])
        if value and not re.fullmatch(r'.+/status/[A-Za-z0-9_-]+', value):
            raise forms.ValidationError('Informe o link completo da página de status /status/nome.')
        return value
    def clean(self):
        d = super().clean()
        if d.get('enabled') and not d.get('page'):
            self.add_error('page', 'Informe a página de status.')
        return d

class BackupConnector(forms.Form):
    enabled = forms.BooleanField(label='Ativar cópia adicional criptografada', required=False, initial=True)
    provider = forms.ChoiceField(label='Destino', choices=[('network','Pasta de rede / NAS (SMB/CIFS)'),('local','Disco ou pasta local adicional'),('onedrive','OneDrive'),('gdrive','Google Drive'),('dropbox','Dropbox'),('s3','AWS S3 / compatível'),('custom','Personalizado (NAS, pasta ou rclone)')])
    method = forms.ChoiceField(label='Método', choices=[('folder','Pasta local ou sincronizada'),('network','Compartilhamento de rede / pasta montada'),('rclone','Destino rclone já autorizado')])
    destination = forms.CharField(label='Caminho completo ou remote:pasta', max_length=500, required=False,
        help_text=r'Windows: \\servidor\backups\nexoit (UNC). Linux: /mnt/backups/nexoit. Nuvem: pasta sincronizada ou remote rclone autorizado. Use uma pasta dedicada ao NexoIT.')
    cloud_config = forms.FileField(label='Arquivo rclone.conf autorizado', required=False, widget=forms.ClearableFileInput(attrs={'accept':'.conf'}))
    cloud_remote = forms.CharField(label='Nome da conta no arquivo (se houver várias)', max_length=100, required=False)
    cloud_folder = forms.CharField(label='Pasta na nuvem', initial='NexoIT', max_length=150, required=False)
    def clean(self):
        d = super().clean()
        if not d.get('enabled'):
            return d
        if d.get('cloud_config'):
            try:
                d['cloud_account'] = parse_account(d['cloud_config'], d.get('provider'), d.get('cloud_remote',''))
            except forms.ValidationError as exc:
                self.add_error('cloud_config', exc)
            if not shutil.which('rclone'):
                self.add_error('cloud_config', 'O rclone não está disponível neste servidor.')
            folder = d.get('cloud_folder') or 'NexoIT'
            if folder.startswith('/') or ':' in folder or '\\' in folder or any(part in ('', '.', '..') for part in folder.split('/')) or any(ord(c)<32 for c in folder):
                self.add_error('cloud_folder', 'Informe uma pasta dedicada, por exemplo NexoIT/Backups.')
            d['cloud_folder'] = folder
            d['method'] = 'rclone'
            return d
        target = d.get('destination','')
        if d.get('provider') == 'network':
            d['method'] = 'network'
        if d.get('method') in ('folder','network'):
            path = Path(os.path.abspath(target)) if target else Path('.')
            if not target or not Path(target).is_absolute():
                self.add_error('destination', 'Informe um caminho absoluto no servidor, inclusive UNC ou montagem de rede.')
            elif path.is_relative_to(settings.DATA_DIR.absolute()):
                self.add_error('destination', 'Escolha uma pasta fora do armazenamento local do NexoIT.')
        elif d.get('method') == 'rclone':
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*:[^\r\n]+', target) or target.startswith('-'):
                self.add_error('destination', 'Use remote:pasta, já configurado no rclone.')
            elif not shutil.which('rclone'):
                self.add_error('method', 'O rclone ainda não está instalado no servidor.')
        return d

@administrator
@require_http_methods(['GET','POST'])
def configure(request, kind):
    forms_by_kind = {'osticket': TicketConnector, 'monitoring': KumaConnector, 'backup': BackupConnector}
    titles = {'osticket': 'Vincular osTicket', 'monitoring': 'Vincular Uptime Kuma', 'backup': 'Destino adicional de backup'}
    descriptions = {
        'osticket': 'O NexoIT importa chamados via uma conta MySQL/MariaDB com permissão SELECT. A API padrão do osTicket não lista chamados. Crie a conta somente leitura no seu osTicket antes de vincular.',
        'monitoring': 'Cole somente o link da página de status que contém os monitores. Os endereços da API são preenchidos automaticamente.',
        'backup': 'Mantenha o backup local verificado e escolha uma segunda cópia. Os arquivos são criptografados antes de sair do NexoIT. Guarde a chave SECRET_KEY original em local seguro, separada das cópias; ela é necessária para recuperação. Para rede, use um caminho UNC ou montagem acessível pela conta do serviço. O teste de destino usa um arquivo temporário sem dados corporativos. A pasta sincronizada depende do cliente de nuvem; rclone precisa estar autorizado no servidor.',
    }
    if kind not in forms_by_kind:
        raise Http404
    existing = saved(kind)
    initial = dict(existing or effective(kind))
    if kind == 'monitoring':
        initial['page'] = initial.get('page') or initial.get('KUMA_STATUS_URL','').replace('/api/status-page/', '/status/')
    if existing is None:
        initial['enabled'] = True
    if kind == 'osticket':
        initial['OSTICKET_PORT'] = initial.get('OSTICKET_PORT') or 3306
        initial['OSTICKET_PREFIX'] = initial.get('OSTICKET_PREFIX') or 'ost_'
        initial['OSTICKET_TIME_ZONE'] = initial.get('OSTICKET_TIME_ZONE') or settings.TIME_ZONE
    for field in ('OSTICKET_PASSWORD','OSTICKET_SLA_TOKEN'):
        initial.pop(field, None)
    form = forms_by_kind[kind](request.POST if request.method == 'POST' else None, request.FILES if request.method == 'POST' else None, initial=initial)
    back = {'osticket':'tickets','monitoring':'monitoring','backup':'backups'}[kind]
    if request.method == 'POST' and form.is_valid():
        value = form.cleaned_data.copy()
        account = None
        cloud_folder = None
        if kind == 'backup':
            account = value.pop('cloud_account', None)
            value.pop('cloud_config', None)
            value.pop('cloud_remote', None)
            cloud_folder = value.pop('cloud_folder', None)
            if account and not request.is_secure():
                form.add_error('cloud_config', 'A importação de credenciais exige HTTPS.')
        if kind == 'osticket':
            for key in ('OSTICKET_PASSWORD','OSTICKET_SLA_TOKEN'):
                value[key] = value.get(key) or (existing or effective(kind)).get(key, '')
            if value['enabled'] and not value['OSTICKET_PASSWORD']:
                form.add_error('OSTICKET_PASSWORD', 'Informe a senha do usuário somente leitura.')
        # A pessoa informa a página que vê no navegador. O código monta os dois endpoints necessários.
        if kind == 'monitoring' and value.get('page'):
            root, slug = value['page'].rsplit('/status/', 1)
            value.update(KUMA_STATUS_URL=f'{root}/api/status-page/{slug}',
                         KUMA_HEARTBEAT_URL=f'{root}/api/status-page/heartbeat/{slug}', KUMA_ADMIN_URL=root)
        if not form.errors:
            # Salvamos a configuração e reiniciamos o estado da sincronização juntos.
            # O worker tenta a conexão no próximo ciclo; o formulário não bloqueia esperando a rede.
            with (backup_lock() if kind == "backup" else nullcontext(True)) as locked:
                if not locked:
                    form.add_error(None, "Backup em execução. Aguarde o término e tente novamente.")
                else:
                    if account:
                        try:
                            remote_name = import_account(account, value['provider'])
                            value['destination'] = f'{remote_name}:{cloud_folder}'
                        except (OSError, forms.ValidationError):
                            form.add_error('cloud_config', 'Não foi possível salvar a conta de nuvem no servidor. Confira permissões.')
                            return render(request, 'nexo_backup_destination.html', {'form':form,'title':titles[kind],'description':descriptions[kind],'back':back})
                    with transaction.atomic():
                        save(kind, value)
                        key = {'osticket':'osticket','monitoring':'monitoring','backup':'backup-copy'}[kind]
                        SyncState.objects.update_or_create(key=key, defaults={'last_success':None,'last_attempt':None,'error':''})
                        if kind == 'backup':
                            SyncState.objects.update_or_create(key='backup-test', defaults={'last_success':None,'last_attempt':None,'error':''})
                        if kind == 'osticket':
                            Ticket.objects.update(sla_computed_at=None)
                            SyncState.objects.update_or_create(key='ticket-sla', defaults={'last_success':None,'last_attempt':None,'error':''})
                        if kind == 'backup' and value['enabled']:
                            ensure_default_backup()
                        log(request, 'Conector configurado', kind)
                    messages.success(request, 'Configuração salva. A execução será feita no próximo ciclo; acompanhe o status.')
                    return redirect(back)
    return render(request,'nexo_backup_destination.html' if kind=='backup' else 'form.html', {'form':form,'title':titles[kind],'description':descriptions[kind],'back':back})

def ensure_default_backup():
    # Uma única rotina automática protege o banco local. O histórico antigo continua disponível.
    if not BackupJob.objects.filter(active=True,auto_snapshot=True).exists():
        item, _ = BackupJob.objects.get_or_create(name='Backup diário NexoIT', defaults={'target':'Banco de dados NexoIT','schedule_mode':'daily','retention_days':30,'schedule_since':timezone.now(),'run_requested_at':timezone.now()})
        item.active, item.auto_snapshot = True, True
        item.save(update_fields=['active','auto_snapshot'])

@administrator
@require_POST
def enable_default_backup(request):
    with backup_lock() as locked:
        if not locked:
            messages.error(request,'Backup em execução. Tente novamente em instantes.')
            return redirect('backups')
        with transaction.atomic():
            ensure_default_backup()
            log(request, 'Backup padrão habilitado')
    messages.success(request, 'Backup automático diário habilitado. O próximo ciclo verifica o banco local.')
    return redirect('backups')


@administrator
@require_POST
def test_backup(request):
    if not effective('backup'):
        messages.error(request,'Configure e ative o destino primeiro.')
        return redirect('backups')
    with backup_lock() as locked:
        if not locked:
            messages.error(request,'Backup em execução. Aguarde e tente novamente.')
            return redirect('backups')
        SyncState.objects.update_or_create(key='backup-test', defaults={'last_success':None,'last_attempt':None,'error':''})
        SyncState.objects.filter(key='backup-copy').update(last_attempt=None)
    messages.success(request,'Teste de destino solicitado. Veja o resultado no próximo ciclo do worker.')
    return redirect('backups')
