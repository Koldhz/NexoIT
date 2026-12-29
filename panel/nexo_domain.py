"""Administrator-only HTTPS domain setup, reauthenticated before queuing host work."""
from ipaddress import ip_address
import json
import os
import subprocess
import sys
from django import forms
from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from . import domain_queue
from .nexo_mfa import attempt
from .views import administrator, log


class DomainForm(forms.Form):
    domain=forms.CharField(label='Domínio público',max_length=253,widget=forms.TextInput(attrs={'placeholder':'painel.exemplo.com','autocomplete':'off'}))
    def clean_domain(self):
        try:
            return domain_queue.normalize_domain(self.cleaned_data['domain'])
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from None


def dns_lookup(domain):
    # Bounded lookup only. No HTTP requests to user-supplied destinations.
    try:
        result=subprocess.run([sys.executable,'-c','import socket,json,sys; print(json.dumps(sorted({r[4][0] for r in socket.getaddrinfo(sys.argv[1],443,type=socket.SOCK_STREAM)})))',domain],capture_output=True,text=True,timeout=5,check=True)
        return sorted({str(ip_address(a)) for a in json.loads(result.stdout)})[:16]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return []


@administrator
@never_cache
@require_http_methods(['GET','POST'])
def domain_settings(request):
    available=not settings.LOCAL_TEST_MODE and request.is_secure() and domain_queue.ready()
    form=DomainForm(request.POST if request.method=='POST' else None)
    addresses=None
    if request.method=='POST' and form.is_valid():
        name=form.cleaned_data['domain']
        if request.POST.get('action')=='check':
            addresses=dns_lookup(name)
        elif request.POST.get('action')=='apply':
            if not available:
                messages.error(request,'Executor indisponível. Use a instalação HTTPS da VM.')
            elif not attempt(request.user.pk,'domain-change') or not request.user.check_password(request.POST.get('password','')):
                messages.error(request,'Senha inválida ou limite de tentativas atingido.')
            elif request.POST.get('acknowledge')!='yes':
                messages.error(request,'Confirme que o endereço anterior e os agentes podem precisar de reconfiguração.')
            else:
                addresses=dns_lookup(name)
                if not any(ip_address(address).version == 4 for address in addresses):
                    messages.error(request,'O domínio precisa de um registro IPv4 (A) válido antes de aplicar.')
                else:
                    try:
                        domain_queue.enqueue(name,request.user.pk)
                        log(request,'Alteração de domínio solicitada',name)
                        messages.success(request,'Solicitação agendada. Aguarde a configuração e validação HTTPS.')
                        return redirect('domain_settings')
                    except (ValueError,OSError) as exc:
                        messages.error(request,str(exc) if isinstance(exc,ValueError) else 'Não foi possível agendar a alteração.')
    return render(request,'nexo_domain.html',{'form':form,'state':domain_queue.state(),'executor_ready':available,
        'addresses':addresses,'current_url':request.build_absolute_uri('/').rstrip('/'),'bind_ip':os.getenv('BIND_IP',''),
        'public_mode':os.getenv('CADDY_CONFIG')=='Caddyfile.public'})
