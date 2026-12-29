"""Local knowledge and personnel process checklists; never changes external accounts."""
import csv
from datetime import timedelta
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.db.models import F
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .models import LocalArticle, LifecycleCase, LifecycleTask, InventoryDevice, SoftwareLicense, AssetMaintenance
from .nexo_ops import backup_summary
from .views import log


class ArticleForm(forms.ModelForm):
    class Meta:
        model = LocalArticle
        fields = ['title', 'category', 'body']


@login_required
def articles(request):
    query = request.GET.get('q', '').strip()[:120]
    items = LocalArticle.objects.all()
    if query:
        items = items.filter(Q(title__icontains=query) | Q(body__icontains=query) | Q(category__icontains=query))
    return render(request, 'nexo_local_knowledge.html', {'items': Paginator(items, 20).get_page(request.GET.get('page')), 'query': query})


@login_required
def article_detail(request, pk):
    return render(request, 'nexo_local_article.html', {'article': get_object_or_404(LocalArticle, pk=pk)})


@login_required
@require_http_methods(['GET', 'POST'])
def article_edit(request, pk=None):
    instance = get_object_or_404(LocalArticle, pk=pk) if pk is not None else None
    form = ArticleForm(request.POST if request.method == 'POST' else None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            article = form.save(commit=False)
            article.author = request.user
            article.save()
            log(request, 'Artigo local salvo', f'ID {article.pk}')
        return redirect('local_article', pk=article.pk)
    return render(request, 'form.html', {'form': form, 'title': 'Artigo local', 'back': 'local_knowledge'})


CHECKLISTS = {
    'onboarding': ['Confirmar aprovação e perfil de acesso', 'Preparar equipamento', 'Criar contas autorizadas', 'Configurar MFA e acessos', 'Conferir inventário e termo de entrega'],
    'offboarding': ['Confirmar data e autorização', 'Revogar acessos e sessões', 'Transferir dados conforme autorização', 'Recolher equipamento e conferir inventário', 'Registrar encerramento'],
}


class CaseForm(forms.ModelForm):
    class Meta:
        model = LifecycleCase
        fields = ['kind', 'subject', 'due_on']
        widgets = {'due_on': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}


@login_required
def cases(request):
    items = LifecycleCase.objects.prefetch_related('tasks')
    return render(request, 'nexo_cases.html', {'items': Paginator(items, 20).get_page(request.GET.get('page'))})


@login_required
@require_http_methods(['GET', 'POST'])
def case_new(request):
    form = CaseForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            case = form.save()
            LifecycleTask.objects.bulk_create([LifecycleTask(case=case, title=title) for title in CHECKLISTS[case.kind]])
            log(request, 'Processo de pessoal criado', f'ID {case.pk}')
        return redirect('lifecycle_cases')
    return render(request, 'form.html', {'form': form, 'title': 'Novo processo de pessoal', 'back': 'lifecycle_cases'})


@login_required
@require_POST
def task_complete(request, pk):
    with transaction.atomic():
        item = get_object_or_404(LifecycleTask, pk=pk)
        if LifecycleTask.objects.filter(pk=item.pk, completed_at__isnull=True).update(completed_at=timezone.now(), completed_by=request.user):
            log(request, 'Etapa de pessoal concluída', f'ID {item.pk}')
    return redirect('lifecycle_cases')


def operational_metrics():
    now = timezone.now()
    today = timezone.localdate()
    backup = backup_summary()
    return [
        ('Dispositivos ativos', InventoryDevice.objects.filter(active=True).count()),
        ('Dispositivos sem relatório nas últimas 24h', InventoryDevice.objects.filter(active=True).filter(Q(last_seen__isnull=True) | Q(last_seen__lt=now-timedelta(hours=24))).count()),
        ('Licenças com saldo negativo', SoftwareLicense.objects.filter(allocated__gt=F('seats')).count()),
        ('Licenças vencidas', SoftwareLicense.objects.filter(expires_on__lt=today).count()),
        ('Manutenções atrasadas', AssetMaintenance.objects.filter(due_on__lt=today, completed_at__isnull=True).count()),
        ('Processos com etapas pendentes', LifecycleCase.objects.filter(tasks__completed_at__isnull=True, tasks__isnull=False).distinct().count()),
        ('Rotinas de backup em atenção', backup['attention']),
    ]


@login_required
def operations_report(request):
    metrics = operational_metrics()
    if request.GET.get('format') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="nexoit-operacao.csv"'
        response.write('\ufeff')
        output = csv.writer(response, delimiter=';')
        output.writerow(['Indicador', 'Valor'])
        output.writerows(metrics)
        return response
    return render(request, 'nexo_operations_report.html', {'metrics': metrics, 'now': timezone.localtime()})
