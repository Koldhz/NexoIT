"""Restauração por navegador: valida, confirma e entrega ao executor restrito do host."""
from django import forms
from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.http import HttpResponse
from django.core.paginator import Paginator
from django.views.decorators.cache import never_cache
from datetime import datetime, timezone
import hashlib
from django.views.decorators.http import require_http_methods
from cryptography.fernet import InvalidToken

from . import restore_queue
from .nexo_mfa import attempt
from .views import administrator, log


@administrator
@never_cache
@require_http_methods(['GET','POST'])
def recovery_key(request):
    fingerprint = hashlib.sha256(settings.SECRET_KEY.encode()).hexdigest()[:12]
    if request.method == 'POST':
        if not request.is_secure() or settings.LOCAL_TEST_MODE:
            messages.error(request, 'O download da chave exige HTTPS na instalação.')
        elif not attempt(request.user.pk, 'recovery-key') or not request.user.check_password(request.POST.get('password','')):
            messages.error(request, 'Senha inválida ou limite de tentativas atingido.')
        elif request.POST.get('acknowledge') != 'yes':
            messages.error(request, 'Confirme que guardará a chave separadamente do backup.')
        else:
            log(request, 'Chave de recuperação exportada', fingerprint)
            response = HttpResponse(settings.SECRET_KEY+'\n', content_type='application/octet-stream')
            response['Content-Disposition'] = 'attachment; filename="nexoit-recovery-'+fingerprint+'.key"'
            response['X-Content-Type-Options'] = 'nosniff'
            return response
    return render(request, 'nexo_recovery_key.html', {'fingerprint':fingerprint})


@administrator
def restore_history(request):
    entries = restore_queue.history()
    labels = {'validated':'Validado','queued':'Na fila','running':'Executando','success':'Sucesso','failed':'Falha','cancelled':'Cancelado','expired':'Expirado'}
    for item in entries:
        item['label'] = labels.get(item.get('status'),'Desconhecido')
        item['when'] = datetime.fromtimestamp(item.get('finished') or item.get('started') or item.get('created',0), timezone.utc)
    page=Paginator(entries,25).get_page(request.GET.get('page'))
    return render(request, 'nexo_restore_history.html', {'entries':page})


class RestoreForm(forms.Form):
    backup = forms.FileField(label='Arquivo de backup (.nexobak)', widget=forms.ClearableFileInput(attrs={'accept':'.nexobak'}))
    key = forms.FileField(required=False, label='Chave original (.key) — opcional nesta mesma instalação', widget=forms.ClearableFileInput(attrs={'accept':'.key'}))


@administrator
@require_http_methods(['GET','POST'])
def restore(request):
    available = not settings.LOCAL_TEST_MODE and request.is_secure() and restore_queue.executor_ready()
    form = RestoreForm()
    error = ''
    review = settings.DATA_DIR/'restore-review-required'
    if request.method == 'POST':
        action = request.POST.get('action')
        if not request.is_secure() or settings.LOCAL_TEST_MODE:
            messages.error(request, 'A restauração pelo navegador exige a implantação HTTPS da VM.')
            return redirect('backup_restore')
        try:
            if action == 'stage':
                form = RestoreForm(request.POST, request.FILES)
                if not available:
                    raise ValueError('Executor de restauração não está disponível.')
                if form.is_valid():
                    state = restore_queue.stage(form.cleaned_data['backup'], form.cleaned_data['key'], request.user.pk)
                    log(request, 'Backup validado para restauração', state['id'])
                    messages.success(request, 'Backup e chave conferidos. Nenhum dado foi substituído.')
                    return redirect('backup_restore')
            elif action == 'confirm':
                if not attempt(request.user.pk, 'restore') or not request.user.check_password(request.POST.get('password','')):
                    raise ValueError('Senha inválida ou limite de tentativas atingido.')
                if request.POST.get('confirmation') != 'RESTAURAR':
                    raise ValueError('Digite RESTAURAR para confirmar.')
                restore_queue.confirm(request.POST.get('job_id',''), request.user.pk)
                log(request, 'Restauração confirmada', request.POST.get('job_id',''))
                messages.success(request, 'Restauração agendada. Aguarde; o painel ficará temporariamente indisponível.')
                return redirect('backup_restore')
            elif action == 'cancel':
                restore_queue.cancel(request.POST.get('job_id',''), request.user.pk)
                messages.success(request, 'Solicitação cancelada. O banco atual não foi alterado.')
                return redirect('backup_restore')
            elif action == 'resume':
                if request.POST.get('review') != 'yes':
                    raise ValueError('Confirme a revisão das integrações.')
                review.unlink(missing_ok=True)
                log(request, 'Integrações liberadas após restauração')
                messages.success(request, 'Sincronizações externas liberadas.')
                return redirect('backup_restore')
        except InvalidToken:
            error = 'RST-KEY: a chave não corresponde ao backup ou o arquivo está corrompido.'
        except (ValueError, OSError) as exc:
            # Não enviamos mensagens de I/O do sistema (podem conter caminhos privados).
            error = 'RST-VALIDATION: ' + str(exc) if isinstance(exc, ValueError) else 'RST-IO: falha de leitura/gravação ou espaço insuficiente.'
        except Exception:
            error = 'RST-VALIDATION: não foi possível validar o banco NexoIT. Confira o arquivo.'
    state = restore_queue.read_state()
    return render(request, 'nexo_restore.html', {'form':form, 'state':state, 'executor_ready':available,
        'can_confirm':state.get('owner') == request.user.pk, 'review_required':review.exists(), 'error':error})
