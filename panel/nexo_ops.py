"""Local operational records. All changes use authenticated POST and audit logs."""
from datetime import timedelta, time
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Q, Subquery
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from .models import BackupJob, BackupEvent, BackupArtifact, NetworkAsset, SyncState
from .backup_schedule import WEEKDAYS, due, next_run
from .backup_files import backup_lock
from .backup_errors import error_code
from .views import administrator, log


class BackupJobForm(forms.ModelForm):
    schedule_weekdays = forms.MultipleChoiceField(label='Dias da semana', choices=WEEKDAYS, widget=forms.CheckboxSelectMultiple, required=False)
    class Meta:
        model = BackupJob
        fields = ['name', 'target', 'active', 'auto_snapshot', 'schedule_mode', 'schedule_time',
                  'schedule_weekdays','schedule_anchor','schedule_monthday','frequency_hours','retention_days']
        widgets = {'schedule_time': forms.TimeInput(format='%H:%M', attrs={'type':'time'}),
                   'schedule_anchor': forms.DateInput(format='%Y-%m-%d', attrs={'type':'date'})}
        help_texts = {'auto_snapshot': 'Protege apenas o banco NexoIT. Outros sistemas têm registro manual.',
                      'schedule_anchor':'Primeiro dia da sequência; repete a cada 14 dias.',
                      'schedule_monthday':'Se o mês for mais curto, executa no último dia.',
                      'retention_days':'Remove apenas snapshots criados e registrados pelo NexoIT; conserva a cópia válida mais recente.'}

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for key in ('schedule_time','schedule_monthday','frequency_hours','retention_days','schedule_mode'):
            self.fields[key].required=False
        if self.instance.pk:
            self.initial['schedule_weekdays']=[str(day) for day in self.instance.schedule_weekdays]
        else:
            self.initial.update(schedule_mode='daily',schedule_time='02:00',retention_days=30,
                                schedule_weekdays=['0'],schedule_anchor=timezone.localdate())

    def clean(self):
        data = super().clean()
        auto = data.get('auto_snapshot')
        mode=data.get('schedule_mode') or 'interval'
        data['schedule_mode']=mode if auto else 'interval'
        data['schedule_time']=data.get('schedule_time') or time(2)
        data['schedule_monthday']=data.get('schedule_monthday') or 1
        data['frequency_hours']=data.get('frequency_hours') or 24
        data['retention_days']=data.get('retention_days') or 0
        data['schedule_weekdays']=[int(d) for d in data.get('schedule_weekdays',[])]
        if auto and mode=='weekly' and not data['schedule_weekdays']:
            self.add_error('schedule_weekdays','Selecione pelo menos um dia.')
        if auto and mode=='fortnightly' and not data.get('schedule_anchor'):
            self.add_error('schedule_anchor','Informe a primeira data.')
        return data


class BackupEventForm(forms.ModelForm):
    class Meta:
        model = BackupEvent
        fields = ['kind', 'result', 'occurred_at', 'notes']
        widgets = {'occurred_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M')}

    def clean_occurred_at(self):
        value = self.cleaned_data['occurred_at']
        if value > timezone.now():
            raise forms.ValidationError('Informe uma data que já ocorreu.')
        return value


class NetworkAssetForm(forms.ModelForm):
    class Meta:
        model = NetworkAsset
        fields = ['name', 'kind', 'site', 'address', 'vlan', 'notes']


def backup_rows():
    latest = BackupEvent.objects.filter(job=OuterRef('pk'), kind='backup').filter(Q(source='snapshot') | Q(job__auto_snapshot=False))
    restore = BackupEvent.objects.filter(job=OuterRef('pk'), kind='restore')
    latest_artifact = BackupArtifact.objects.filter(job=OuterRef('pk')).order_by('-created_at','-pk')
    return BackupJob.objects.annotate(
        last_backup=Subquery(latest.values('occurred_at')[:1]),
        last_result=Subquery(latest.values('result')[:1]),
        last_notes=Subquery(latest.values('notes')[:1]),
        last_success=Subquery(latest.filter(result='success').values('occurred_at')[:1]),
        last_restore=Subquery(restore.values('occurred_at')[:1]),
        restore_result=Subquery(restore.values('result')[:1]),
        last_size=Subquery(latest_artifact.values('size_bytes')[:1]),
    )


def backup_status(job, now):
    if not job.active:
        return 'Desativado', 'disabled'
    if job.auto_snapshot:
        unfinished = job.last_attempt_at and (not job.last_backup or job.last_attempt_at > job.last_backup)
        if unfinished and now - job.last_attempt_at < timedelta(minutes=15):
            return 'Executando', 'warning'
        if job.run_requested_at:
            return 'Na fila', 'warning'
        if unfinished:
            return 'Execução interrompida', 'expired'
    if job.last_result == 'failure':
        return 'Falha', 'expired'
    if job.last_backup is None:
        return 'Sem registro', 'warning'
    if job.auto_snapshot and job.schedule_mode != 'interval':
        if due(job, now-timedelta(minutes=5), job.last_success):
            return 'Atrasado', 'warning'
        return 'Em dia', 'healthy'
    if now - job.last_backup >= timedelta(hours=job.frequency_hours):
        return 'Atrasado', 'warning'
    return 'Em dia', 'healthy'


def backup_summary():
    now = timezone.now()
    total = attention = 0
    for job in backup_rows().filter(active=True).iterator():
        total += 1
        attention += backup_status(job, now)[1] != 'healthy'
    from .connector_config import effective
    if effective('backup'):
        total += 1
        attention += SyncState.objects.filter(key__in=['backup-copy','backup-test'],error__gt='').exists()
    if SyncState.objects.filter(key='backup-retention',error__gt='').exists() and attention < total:
        attention += 1
    return {'total': total, 'attention': attention}


@login_required
def backups(request):
    jobs = Paginator(backup_rows(), 25).get_page(request.GET.get('page'))
    now = timezone.now()
    for job in jobs:
        job.status_label, job.status_code = backup_status(job, now)
        job.next_run = next_run(job, now, job.last_success) if job.auto_snapshot and job.active else None
        job.error_code = error_code(job.last_notes) if job.last_result == 'failure' else ''
    from .connector_config import effective
    worker = SyncState.objects.filter(key='backup-worker').first()
    states = {name: SyncState.objects.filter(key=f'backup-{name}').first() for name in ('copy','test','retention')}
    context = {f'{name}_sync': state for name, state in states.items()}
    context.update({f'{name}_error_code':error_code(state.error) if state and state.error else '' for name, state in states.items()})
    return render(request, 'nexo_backups.html', {'jobs': jobs, 'review_required': (settings.DATA_DIR/'restore-review-required').exists(), 'default_active': BackupJob.objects.filter(active=True, auto_snapshot=True).exists(), 'destination':effective('backup'), 'worker':worker, 'worker_recent':bool(worker and worker.last_attempt and now-worker.last_attempt < timedelta(minutes=5)), **context})


@administrator
@require_http_methods(['GET', 'POST'])
def backup_edit(request, pk=None):
    job = get_object_or_404(BackupJob, pk=pk) if pk is not None else None
    form = BackupJobForm(request.POST if request.method == 'POST' else None, instance=job)
    if request.method == 'POST' and form.is_valid():
        try:
            with backup_lock() as locked:
                if not locked:
                    form.add_error(None, 'Backup em execução. Aguarde o término e tente novamente.')
                else:
                    with transaction.atomic():
                        item = form.save(commit=False)
                        schedule_fields={'schedule_mode','schedule_time','schedule_weekdays','schedule_anchor','schedule_monthday','active','auto_snapshot'}
                        if item.auto_snapshot and (job is None or schedule_fields.intersection(form.changed_data)):
                            item.schedule_since=timezone.now()
                        item.save()
                        log(request, 'Rotina de backup salva', f'ID {item.pk}')
        except IntegrityError:
            form.add_error('name', 'Nome de backup já cadastrado.')
        else:
            if not form.errors:
                return redirect('backups')
    return render(request, 'nexo_backup_form.html', {'form': form, 'title': 'Configurar backup', 'back': 'backups'})


@administrator
@require_POST
def backup_run_now(request, pk):
    with transaction.atomic():
        job = get_object_or_404(BackupJob, pk=pk, active=True, auto_snapshot=True)
        if not job.run_requested_at:
            job.run_requested_at=timezone.now()
            job.save(update_fields=['run_requested_at'])
            log(request,'Execução de backup solicitada',f'ID {job.pk}')
    messages.success(request,'Backup solicitado. O worker executará no próximo ciclo disponível.')
    return redirect('backups')


@login_required
@require_http_methods(['GET', 'POST'])
def backup_record(request, pk):
    job = get_object_or_404(BackupJob, pk=pk)
    if not job.active:
        return redirect('backups')
    form = BackupEventForm(request.POST if request.method == 'POST' else None, initial={'occurred_at': timezone.localtime().replace(second=0, microsecond=0)})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            # Re-check active state inside the write transaction.
            job = get_object_or_404(BackupJob.objects.select_for_update(), pk=pk, active=True)
            event = form.save(commit=False)
            event.job, event.actor = job, request.user
            event.save()
            log(request, 'Resultado de backup registrado', f'ID {event.pk}: {event.kind}/{event.result}')
        return redirect('backup_history', pk=job.pk)
    return render(request, 'form.html', {'form': form, 'title': f'Registrar resultado — {job.name}', 'back': 'backups'})


@login_required
def backup_history(request, pk):
    job = get_object_or_404(BackupJob, pk=pk)
    events = Paginator(job.events.select_related('actor'), 50).get_page(request.GET.get('page'))
    for event in events:
        event.error_code = error_code(event.notes) if event.result == 'failure' else ''
    artifacts = job.artifacts.order_by('-created_at', '-pk')[:50]
    return render(request, 'nexo_backup_history.html', {'job': job, 'events': events, 'artifacts':artifacts})


@administrator
@require_http_methods(['GET'])
def backup_download(request, pk, artifact_id):
    # Somente o administrador autenticado, com TLS, pode obter uma cópia cifrada.
    from django.conf import settings
    import hashlib
    from .backup_files import local_file
    from .backup_transport import LIMIT
    from .connector_config import encryption
    artifact = get_object_or_404(BackupArtifact, job_id=pk, pk=artifact_id, local_deleted_at__isnull=True)
    if not request.is_secure() and not settings.LOCAL_TEST_MODE:
        return HttpResponse('HTTPS obrigatório.', status=403)
    with backup_lock() as locked:
        if not locked:
            messages.error(request, 'Backup em uso. Aguarde a conclusão e tente novamente.')
            return redirect('backup_history', pk=pk)
        try:
            path = local_file(artifact)
            if path.stat().st_size > LIMIT:
                messages.error(request, 'BKP-LIMIT: snapshot acima do limite de exportação criptografada (256 MiB).')
                return redirect('backup_history', pk=pk)
            data = path.read_bytes()
            if len(data) != artifact.size_bytes or hashlib.sha256(data).hexdigest() != artifact.sha256:
                raise ValueError()
            payload = encryption('snapshot export').encrypt(data)
        except (OSError, ValueError):
            messages.error(request, 'BKP-INTEGRITY: arquivo indisponível ou inválido.')
            return redirect('backup_history', pk=pk)
    log(request, 'Snapshot exportado', f'ID {artifact.pk}')
    response = HttpResponse(payload, content_type='application/octet-stream')
    response['Content-Disposition'] = f'attachment; filename="{artifact.filename}.nexobak"'
    response['Cache-Control'] = 'no-store'
    return response


@login_required
def network(request):
    query = request.GET.get('q', '').strip()[:120]
    items = NetworkAsset.objects.all()
    if query:
        items = items.filter(Q(name__icontains=query) | Q(site__icontains=query) | Q(address__icontains=query))
    return render(request, 'nexo_network.html', {'items': Paginator(items, 40).get_page(request.GET.get('page')), 'query': query})


@login_required
@require_http_methods(['GET', 'POST'])
def network_edit(request, pk=None):
    asset = get_object_or_404(NetworkAsset, pk=pk) if pk is not None else None
    form = NetworkAssetForm(request.POST if request.method == 'POST' else None, instance=asset)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                item = form.save()
                log(request, 'Ativo de rede salvo', f'ID {item.pk}')
        except IntegrityError:
            form.add_error(None, 'Este endereço já está cadastrado na unidade.')
        else:
            return redirect('network')
    return render(request, 'form.html', {'form': form, 'title': 'Ativo de rede', 'back': 'network'})


@administrator
@require_POST
def network_delete(request, pk):
    with transaction.atomic():
        item = get_object_or_404(NetworkAsset, pk=pk)
        item.delete()
        log(request, 'Ativo de rede excluído', f'ID {pk}')
    messages.success(request, 'Ativo removido.')
    return redirect('network')
