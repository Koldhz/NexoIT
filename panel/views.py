import hashlib
import hmac
from decimal import Decimal
from datetime import date, timedelta
from functools import wraps
from ipaddress import ip_address
from urllib.parse import urlparse
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum, Q, Count, F, DecimalField, ExpressionWrapper, Min, OuterRef, Subquery
from django.db.models.deletion import ProtectedError
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods, require_safe
from django.http import HttpResponse
from django.http import Http404, HttpResponseBadRequest
from django.db import connection
from .forms import PersonForm, ServiceForm, RoutineForm, TechnicianCreateForm, TechnicianEditForm, OptionalSetPasswordForm
from .models import Person, Equipment, Service, Routine, RoutineCompletion, Ticket, SyncState, AuditEvent, LoginAttempt
from .models import Branding
from .forms import BrandingForm
from .forms import QuickLinkForm
from .models import QuickLink, KnowledgeArticle
from .models import EquipmentMovement, Improvement, ServiceMonitor, RoutinePeriod
from .routine_history import sync_all as sync_routine_history, sync_routine
from .forms import StockEquipmentForm, EquipmentMoveForm, ImprovementForm, DateRangeForm
from .forms import InventoryEquipmentForm, InventorySectorForm
from .operating_systems import FILTERS, SYSTEMS, system_label
from .models import InventorySector
from .inventory_workbook import inventory_workbook


def health(request):
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1')
    return HttpResponse('ok', content_type='text/plain')

def administrator(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped

def log(request, action, detail=''):
    AuditEvent.objects.create(actor=request.user if request.user.is_authenticated else None, action=action, detail=detail[:255])

def routine_rows():
    today = timezone.localdate()
    routines = list(Routine.objects.filter(active=True))
    starts = {routine.pk: routine.period_start(today) for routine in routines}
    completions = RoutineCompletion.objects.filter(
        routine_id__in=starts, period_start__in=set(starts.values()), voided_at__isnull=True
    ).select_related('completed_by')
    current = {(item.routine_id, item.period_start): item for item in completions}
    rows = [{'task': routine, 'completion': current.get((routine.pk, starts[routine.pk]))} for routine in routines]
    return sorted(rows, key=lambda row: (bool(row['completion']), row['task'].title.casefold()))


def filter_dates(items, field, form):
    if not form.is_valid():
        return items.none()
    for key, lookup in [('start', 'gte'), ('end', 'lte')]:
        value = form.cleaned_data.get(key)
        if value:
            items = items.filter(**{f'{field}__date__{lookup}': value})
    return items


def ticket_summary():
    opened = list(Ticket.objects.filter(state='open'))
    counts = {key: sum(ticket.sla_status == key for ticket in opened) for key in ['healthy', 'warning', 'overdue', 'unknown']}
    maximum = max(counts.values(), default=1) or 1
    labels = {'healthy':'No prazo', 'warning':'Perto do prazo', 'overdue':'Atrasados', 'unknown':'Sem confirmação'}
    return {'counts': counts, 'chart': [{'label':labels[key], 'total':count, 'percent':round(count*100/maximum), 'status':key} for key,count in counts.items()],
        'attention': sorted([ticket for ticket in opened if ticket.sla_status in ['warning','overdue']], key=lambda ticket: ticket.due_at)}


def monitor_summary():
    monitors = list(ServiceMonitor.objects.all())
    return {'monitors': monitors, 'up': sum(m.current_status == 'up' for m in monitors),
        'down': sum(m.current_status == 'down' for m in monitors), 'unknown': sum(m.current_status not in ['up','down'] for m in monitors)}

@login_required
def dashboard(request):
    from .nexo_ops import backup_summary
    chart = equipment_category_chart()
    active_services = Service.objects.filter(active=True)
    alerts = [service for service in active_services if service.status != 'healthy']
    rows = routine_rows()
    sla = ticket_summary()
    monitoring_summary = monitor_summary()
    unavailable = [monitor for monitor in monitoring_summary['monitors'] if monitor.current_status == 'down']
    return render(request, 'dashboard.html', {'backup_summary': backup_summary(), 'chart': chart, 'item_count': sum(bar['total'] for bar in chart), 'people_count': Person.objects.count(), 'active_services_count': len(active_services), 'alerts': alerts, 'open_tickets': Ticket.objects.filter(state='open').count(), 'routine_rows': rows[:6], 'pending_count': sum(not row['completion'] for row in rows), 'today': timezone.localdate(), 'sync': SyncState.objects.filter(key='osticket').first(), 'sla': sla, 'monitoring': monitoring_summary, 'attention_routines': [row for row in rows if not row['completion']][:5], 'unavailable': unavailable, 'stock_count': Equipment.objects.filter(state='stock').aggregate(n=Sum('quantity'))['n'] or 0})


def equipment_category_chart():
    from .pc_components import CATALOG

    labels = dict(Equipment.COMPUTER_TYPES)
    labels['unclassified'] = 'Tipo a definir'
    labels.update((kind, label) for kind, label in Equipment.KINDS if kind != 'pc')
    for kind, (label, _) in CATALOG.items():
        labels.setdefault(kind, label)
    totals = dict.fromkeys(labels, 0)
    equipment = Equipment.objects.exclude(state__in=('retired', 'discarded', 'disassembled'))
    for kind, computer_type, quantity, parts in equipment.values_list(
            'kind', 'computer_type', 'quantity', 'components').iterator():
        if kind != 'pc':
            totals[kind if kind in totals else 'other'] += quantity
            continue
        totals[computer_type if computer_type in ('desktop', 'notebook') else 'unclassified'] += quantity
        for part in parts:
            category = part['type']
            if category == 'storage':
                technology = part['family'].split(' ', 1)[0].lower()
                if technology in ('ssd', 'hd'):
                    category = technology
            totals[category if category in totals else 'other'] += part['quantity'] * quantity
    maximum = max(totals.values()) or 1
    return [{'label': label, 'total': totals[key], 'percent': round(totals[key] * 100 / maximum)}
            for key, label in labels.items() if totals[key] or key in ('desktop', 'notebook')]

@login_required
def indicators(request):
    from django.db.models.functions import TruncMonth
    today = timezone.localdate()
    form = DateRangeForm(request.GET if request.GET else {'start': today - timedelta(days=89), 'end': today})
    form.fields['start'].required = form.fields['end'].required = True
    valid = form.is_valid()
    if valid and form.cleaned_data['end'] > today:
        form.add_error('end', 'Use uma data até hoje para consultar resultados realizados.')
        valid = False
    context = {'date_form': form, 'valid': valid}
    if valid:
        sync_routine_history()
        start, end = form.cleaned_data['start'], form.cleaned_data['end']
        periods = RoutinePeriod.objects.filter(period_end__gte=start, period_end__lte=end,
            period_end__lt=today, cancelled_at__isnull=True, legacy_execution=False)
        counts = periods.aggregate(total=Count('pk'), done=Count('pk', filter=Q(completion__isnull=False)))
        opened = filter_dates(Ticket.objects.all(), 'created_at', form)
        closed = filter_dates(Ticket.objects.filter(closed_at__isnull=False), 'closed_at', form)
        month_rows = {}
        cursor = start.replace(day=1)
        while cursor <= end:
            month_rows[cursor.strftime('%Y-%m')] = {'month': cursor, 'opened': 0, 'closed': 0, 'total': 0, 'done': 0}
            cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
        for items, field, key in [(opened, 'created_at', 'opened'), (closed, 'closed_at', 'closed')]:
            for row in items.order_by().annotate(month=TruncMonth(field)).values('month').annotate(total=Count('pk')):
                month_rows[row['month'].strftime('%Y-%m')][key] = row['total']
        for row in periods.order_by().annotate(month=TruncMonth('period_end')).values('month').annotate(
                total=Count('pk'), done=Count('pk', filter=Q(completion__isnull=False))):
            month_rows[row['month'].strftime('%Y-%m')].update(total=row['total'], done=row['done'])
        for row in month_rows.values():
            row['rate'] = round(row['done'] * 100 / row['total'], 1) if row['total'] else None
        context.update(total=counts['total'], done=counts['done'], missed=counts['total'] - counts['done'],
            rate=round(counts['done'] * 100 / counts['total'], 1) if counts['total'] else None,
            opened=opened.count(), closed=closed.count(), months=list(month_rows.values()),
            ticket_sync=SyncState.objects.filter(key='osticket').first(),
            audit_since=Routine.objects.aggregate(start=Min('audit_started_on'))['start'])
    return render(request, 'indicators.html', context)


LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_LIMITS = {'ip': 30, 'user': 8}


def login_key(kind, value):
    return hmac.new(settings.SECRET_KEY.encode(), f'{kind}:{value}'.encode(), hashlib.sha256).hexdigest()


def login_block_usernames():
    return {
        login_key('user', username.strip().casefold()): username
        for username in get_user_model().objects.values_list('username', flat=True).iterator()
    }


def active_login_blocks(now, usernames):
    # Legacy counters are hashes. Known usernames can be matched and only IPs
    # could have reached the higher limit.
    return LoginAttempt.objects.filter(window_start__gt=now - LOGIN_WINDOW).filter(
        Q(kind='ip', failures__gte=LOGIN_LIMITS['ip'])
        | Q(kind='user', failures__gte=LOGIN_LIMITS['user'])
        | Q(kind__isnull=True, failures__gte=LOGIN_LIMITS['ip'])
        | Q(kind__isnull=True, key__in=usernames, failures__gte=LOGIN_LIMITS['user'])
    )

def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    from .nexo_setup import available
    if available(request):
        return redirect('local_setup')
    error = ''
    if request.method == 'POST':
        username = request.POST.get('username', '')[:150]
        # Only an explicitly trusted proxy can assert the originating client.
        ip = request.nexoit_client_ip
        keys = {'ip': login_key('ip', ip), 'user': login_key('user', username.strip().casefold())}
        now = timezone.now()
        cutoff = now - LOGIN_WINDOW
        # Failed attempts commit before password verification, including concurrent requests.
        with transaction.atomic():
            LoginAttempt.objects.filter(window_start__lt=now - timedelta(days=1)).delete()
            attempts = {kind: LoginAttempt.objects.get_or_create(key=key)[0] for kind, key in keys.items()}
            blocked = any(
                attempt.window_start > cutoff and attempt.failures >= LOGIN_LIMITS[kind]
                for kind, attempt in attempts.items()
            )
            if not blocked:
                for kind, attempt in attempts.items():
                    if attempt.window_start <= cutoff:
                        attempt.failures = 0
                        attempt.window_start = now
                        attempt.ip_address = None
                    attempt.kind = kind
                    attempt.failures += 1
                    if kind == 'ip' and attempt.failures == LOGIN_LIMITS['ip']:
                        try:
                            attempt.ip_address = ip_address(ip.split('%', 1)[0]).compressed
                        except ValueError:
                            attempt.ip_address = None
                    attempt.save()
        if blocked:
            error = 'Muitas tentativas. Aguarde 15 minutos e tente novamente.'
        else:
            user = authenticate(request, username=username, password=request.POST.get('password', ''))
            if user:
                from .nexo_mfa import begin_challenge
                if begin_challenge(request, user):
                    return redirect('mfa_challenge')
                login(request, user)
                LoginAttempt.objects.filter(key=keys['user']).delete()
                log(request, 'Login realizado')
                return redirect('dashboard')
            error = 'Usuário ou senha inválidos.'
    return render(request, 'login.html', {'error': error})

@administrator
@require_http_methods(['GET'])
def login_blocks(request):
    usernames = login_block_usernames()
    blocks = active_login_blocks(timezone.now(), usernames).order_by('-window_start', '-pk')
    page = Paginator(blocks, 30).get_page(request.GET.get('page'))
    for block in page:
        username = usernames.get(block.key)
        is_user = block.kind == 'user' or (not block.kind and username is not None)
        block.kind_label = 'Usuário' if is_user else 'IP'
        if is_user:
            block.subject_label = username or 'Usuário não identificado'
        else:
            block.subject_label = block.ip_address or 'IP não identificado'
        block.expires_at = block.window_start + LOGIN_WINDOW
    return render(request, 'login_blocks.html', {'page': page})


@administrator
@require_POST
def login_unblock(request, pk):
    with transaction.atomic():
        block = active_login_blocks(timezone.now(), login_block_usernames()).filter(pk=pk).first()
        if block and block.window_start.isoformat() == request.POST.get('window_start'):
            block.delete()
            log(request, 'Bloqueio de login removido', f'Referência {pk}')
            messages.success(request, 'Bloqueio removido.')
        else:
            messages.info(request, 'O bloqueio expirou ou mudou. Confira a lista atual.')
    return redirect('login_blocks')


@login_required
@require_POST
def logout_view(request):
    log(request, 'Logout realizado')
    logout(request)
    return redirect('login')

@login_required
@require_safe
@never_cache
def inventory_download(request):
    with transaction.atomic():
        workbook = inventory_workbook()
    response = HttpResponse(workbook, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="inventario-{timezone.localdate():%Y-%m-%d}.xlsx"'
    return response


@login_required
def inventory(request):
    query = request.GET.get('q', '').strip()[:120]
    people = Person.objects.select_related('sector')
    if query:
        people = people.filter(Q(name__icontains=query) | Q(email__icontains=query) | Q(sector__name__icontains=query) | Q(equipment__description__icontains=query) | Q(equipment__specifications__icontains=query) | Q(equipment__components__icontains=query) | Q(equipment__asset_tag__icontains=query) | Q(equipment__hostname__icontains=query) | Q(equipment__operating_system__icontains=query)).distinct()
    department = request.GET.get('department', '').strip()[:120]
    if department:
        people = people.filter(sector__name=department)
    operating_system = request.GET.get('operating_system', '')
    if operating_system in FILTERS:
        people = people.filter(equipment__kind='pc', equipment__operating_system__iregex=FILTERS[operating_system]).distinct()
    page = Paginator(people.prefetch_related('equipment'), 30).get_page(request.GET.get('page'))
    for person in page:
        person.equipment_quantity = sum(item.quantity for item in person.equipment.all())
        person.operating_systems = list(dict.fromkeys(system_label(item.operating_system)
            for item in person.equipment.all() if item.kind == 'pc' and item.operating_system))
    return render(request, 'inventory.html', {'people': page, 'query': query, 'department': department,
        'card_colors': Person.CardColor.choices,
        'operating_system': operating_system, 'operating_system_choices': SYSTEMS,
        'departments': InventorySector.objects.filter(Q(active=True) | Q(people__isnull=False))
        .values_list('name', flat=True).distinct()})


@login_required
@require_POST
def person_card_color(request, pk):
    color = request.POST.get('card_color')
    if color not in Person.CardColor.values:
        messages.error(request, 'Selecione uma cor disponível.')
        return redirect('inventory')
    with transaction.atomic():
        person = get_object_or_404(Person.objects.select_for_update(), pk=pk)
        if person.card_color != color:
            person.card_color = color
            person.save(update_fields=['card_color', 'updated_at'])
            log(request, 'Cor do card de inventário atualizada', str(person.pk))
    messages.success(request, 'Cor do card salva.')
    return redirect('inventory')


@administrator
def inventory_sectors(request):
    sectors = InventorySector.objects.annotate(person_count=Count('people'))
    return render(request, 'inventory_sectors.html', {'sectors': sectors})


@administrator
def inventory_sector_edit(request, pk=None):
    sector = get_object_or_404(InventorySector, pk=pk) if pk else None
    form = InventorySectorForm(request.POST if request.method == 'POST' else None, instance=sector)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            sector = form.save()
            log(request, 'Setor de inventário salvo', sector.name)
        messages.success(request, 'Setor salvo.')
        return redirect('inventory_sectors')
    return render(request, 'form.html', {'form': form, 'title': 'Editar setor' if pk else 'Adicionar setor',
                                          'back': 'inventory_sectors'})


@administrator
@require_POST
def inventory_sector_delete(request, pk):
    sector = get_object_or_404(InventorySector, pk=pk)
    try:
        with transaction.atomic():
            sector.delete()
            log(request, 'Setor de inventário excluído', sector.name)
    except ProtectedError:
        messages.error(request, 'Altere o setor dos colaboradores vinculados ou desative este setor.')
    else:
        messages.success(request, 'Setor excluído.')
    return redirect('inventory_sectors')

@login_required
def person_edit(request, pk=None):
    if pk is None and not request.user.has_perm('panel.add_person'):
        raise PermissionDenied
    person = get_object_or_404(Person, pk=pk) if pk else Person()
    form = PersonForm(request.POST or None, instance=person)
    revision = person.updated_at.isoformat() if pk else ''
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            if pk and Person.objects.select_for_update().get(pk=pk).updated_at.isoformat() != request.POST.get('revision'):
                form.add_error(None, 'Este cadastro mudou enquanto você editava. Reabra a página antes de salvar.')
            else:
                person = form.save()
                log(request, 'Inventário atualizado', person.name)
                messages.success(request, 'Inventário salvo.')
                if 'add_computer' in request.POST:
                    return redirect('inventory_equipment_new', person_pk=person.pk)
                return redirect('inventory')
    return render_inventory_editor(request, 'person_form.html', form=form, person=person,
                                   revision=revision, title='Editar pessoa' if pk else 'Cadastrar pessoa')

@login_required
@permission_required('panel.delete_person', raise_exception=True)
@require_POST
def person_delete(request, pk):
    with transaction.atomic():
        person = get_object_or_404(Person.objects.select_for_update(), pk=pk)
        items = list(person.equipment.select_for_update())
        EquipmentMovement.objects.bulk_create([
            EquipmentMovement(description=item.description, quantity=item.quantity, origin=person.name,
                              destination='Excluído', note='Exclusão com o cadastro da pessoa', actor=request.user)
            for item in items
        ])
        person.equipment.filter(pk__in=[item.pk for item in items]).delete()
        log(request, 'Pessoa e equipamentos vinculados excluídos', str(person.pk))
        person.delete()
    messages.success(request, 'Pessoa e equipamentos vinculados excluídos.')
    return redirect('inventory')


@login_required
@require_http_methods(['GET', 'POST'])
def inventory_equipment_edit(request, pk=None, person_pk=None):
    items = Equipment.objects.filter(state='assigned', person__isnull=False)
    if pk is None:
        person = get_object_or_404(Person, pk=person_pk)
        item = Equipment(kind='pc', person=person)
    else:
        item = get_object_or_404(items, pk=pk)
    revision = item.updated_at.isoformat() if pk else ''
    form = InventoryEquipmentForm(request.POST or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            current = get_object_or_404(items.select_for_update(), pk=pk) if pk else None
            owner = get_object_or_404(Person.objects.select_for_update(), pk=item.person_id)
            if current and (revision != request.POST.get('revision') or current.updated_at.isoformat() != revision):
                form.add_error(None, 'Este equipamento mudou. Reabra o cadastro antes de salvar.')
            else:
                saved = form.save()
                if current is None:
                    EquipmentMovement.objects.create(equipment=saved, description=saved.description, quantity=saved.quantity,
                        origin='Cadastro', destination=owner.name, actor=request.user)
                Person.objects.filter(pk=owner.pk).update(updated_at=timezone.now())
                log(request, 'Equipamento de inventário atualizado', str(saved.pk))
                messages.success(request, 'Equipamento salvo.')
                if request.GET.get('popup') == '1':
                    return redirect(reverse('person_edit', args=[owner.pk]) + '?popup=1')
                return redirect('inventory')
    title = 'Editar equipamento' if pk else 'Cadastrar computador'
    return render_inventory_editor(request, 'inventory_equipment_form.html', form=form, item=item,
                                   revision=revision, title=title)


def render_inventory_editor(request, content, **context):
    popup = request.GET.get('popup') == '1'
    template = 'inventory_editor_content.html' if popup else 'inventory_editor.html'
    return render(request, template, {'editor_content': content, 'popup': popup, **context})


@login_required
@require_POST
def inventory_equipment_return(request, pk):
    with transaction.atomic():
        item = get_object_or_404(Equipment.objects.select_for_update(), pk=pk, state='assigned', person__isnull=False)
        if item.updated_at.isoformat() != request.POST.get('revision'):
            messages.error(request, 'O equipamento mudou. Confira os dados antes de devolver.')
            return redirect('inventory')
        origin = item.location
        owner_id = item.person_id
        item.state = 'stock'
        item.person = None
        item.save(update_fields=['state', 'person', 'updated_at'])
        Person.objects.filter(pk=owner_id).update(updated_at=timezone.now())
        EquipmentMovement.objects.create(equipment=item, description=item.description, quantity=item.quantity,
            origin=origin, destination=item.location, actor=request.user, note='Devolução pelo inventário')
        log(request, 'Equipamento devolvido ao estoque', str(item.pk))
    messages.success(request, 'Equipamento devolvido ao estoque.')
    return redirect('inventory')


@login_required
def services(request):
    active = list(Service.objects.filter(active=True))
    known = [service for service in active if service.cost is not None and service.renewal_months]
    monthly = sum((service.cost / service.renewal_months for service in known), Decimal('0'))
    query = request.GET.get('q', '').strip()[:120]
    provider = request.GET.get('provider', '').strip()[:120]
    state = request.GET.get('state', 'all')
    if state not in {'all', 'active', 'disabled', 'expired', 'warning', 'healthy'}:
        state = 'all'
    items = Service.objects.all()
    if query:
        items = items.filter(Q(name__icontains=query) | Q(provider__icontains=query))
    if provider:
        items = items.filter(provider=provider)
    if state in {'active', 'disabled'}:
        items = items.filter(active=state == 'active')
    elif state != 'all':
        items = [item for item in items if item.status == state]
    return render(request, 'services.html', {
        'services': Paginator(items, 30).get_page(request.GET.get('page')),
        'total_cost': sum((service.cost for service in active if service.cost is not None), Decimal('0')),
        'unpriced_count': sum(service.cost is None for service in active),
        'monthly_cost': monthly, 'annual_cost': monthly * 12, 'estimated_count': len(known),
        'unestimated_count': len(active) - len(known), 'query': query, 'provider': provider, 'state': state,
        'providers': Service.objects.exclude(provider='').values_list('provider', flat=True).distinct().order_by('provider')})


@login_required
def service_edit(request, pk=None):
    instance = get_object_or_404(Service, pk=pk) if pk else None
    form = ServiceForm(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            saved = form.save()
            log(request, 'Serviço salvo', saved.name)
        messages.success(request, 'Serviço salvo.')
        return redirect('services')
    return render(request, 'form.html', {'form': form, 'title': 'Editar serviço' if pk else 'Cadastrar serviço', 'back': 'services'})

@administrator
@require_POST
def service_delete(request, pk):
    with transaction.atomic():
        service = get_object_or_404(Service, pk=pk)
        log(request, 'Serviço removido', service.name)
        service.delete()
    return redirect('services')

@login_required
@require_POST
def service_status(request, pk):
    action = request.POST.get('action')
    if action not in ['enable', 'disable']:
        return HttpResponseBadRequest('Ação inválida.')
    active = action == 'enable'
    with transaction.atomic():
        service = get_object_or_404(Service, pk=pk)
        if service.active != active:
            service.active = active
            service.save(update_fields=['active'])
            log(request, 'Serviço habilitado' if active else 'Serviço desabilitado', service.name)
    messages.success(request, 'Serviço habilitado.' if active else 'Serviço desabilitado. Cadastro preservado.')
    return redirect('services')

@login_required
def routines(request):
    sync_routine_history()
    history = RoutinePeriod.objects.select_related('completion__completed_by', 'cancelled_by')
    history_view = 'periods' if request.GET.get('view') == 'periods' else 'executions'
    execution_filters = {}
    for key, maximum in [('year', 9999), ('month', 12), ('day', 31)]:
        value = request.GET.get(key, '')
        if value:
            try:
                number = int(value)
                if not 1 <= number <= maximum:
                    raise ValueError
                execution_filters[key] = number
            except (ValueError, TypeError):
                messages.error(request, 'Filtro de data de execução inválido.')
    execution_years = RoutineCompletion.objects.filter(voided_at__isnull=True).datetimes('completed_at', 'year', order='DESC')
    if history_view == 'executions':
        history = history.filter(completion__isnull=False)
        for key, value in execution_filters.items():
            history = history.filter(**{f'completion__completed_at__{key}': value})
        history = history.order_by('-completion__completed_at', '-pk')
    selected = request.GET.get('date', '')
    if selected and history_view == 'periods':
        try:
            reference = date.fromisoformat(selected)
            history = history.filter(period_start__lte=reference, period_end__gte=reference)
        except ValueError:
            messages.error(request, 'Data inválida.')
            selected = ''
    frequency = request.GET.get('frequency', '')
    if frequency in dict(Routine.PERIODS):
        history = history.filter(frequency_snapshot=frequency)
    else:
        frequency = ''
    history_status = request.GET.get('status', '') if history_view == 'periods' else ''
    if history_status == 'done':
        history = history.filter(completion__isnull=False)
    elif history_status == 'cancelled':
        history = history.filter(completion__isnull=True, cancelled_at__isnull=False)
    elif history_status in ['pending', 'missed']:
        history = history.filter(completion__isnull=True, cancelled_at__isnull=True)
        history = history.filter(period_end__lt=timezone.localdate()) if history_status == 'missed' else history.filter(period_end__gte=timezone.localdate())
    else:
        history_status = ''
    rows = routine_rows()
    today = timezone.localdate()
    labels = {'daily': ('Hoje', today.strftime('%d/%m/%Y')), 'weekly': ('Esta semana', 'Desde ' + (today - timedelta(days=today.weekday())).strftime('%d/%m/%Y')), 'monthly': ('Este mês', today.strftime('%m/%Y')), 'annual': ('Este ano', str(today.year))}
    groups = []
    list_labels = {'daily': 'Diárias', 'weekly': 'Semanais', 'monthly': 'Mensais', 'annual': 'Anuais'}
    for group_frequency, _ in Routine.PERIODS:
        tasks = [row for row in rows if row['task'].frequency == group_frequency]
        done = sum(bool(row['completion']) for row in tasks)
        label, period = labels[group_frequency]
        groups.append({'frequency': group_frequency, 'label': label, 'list_label': list_labels[group_frequency], 'period': period, 'rows': sorted(tasks, key=lambda row: bool(row['completion'])), 'done': done, 'total': len(tasks), 'pending': len(tasks) - done})
    history_page = Paginator(history, 30).get_page(request.GET.get('page'))
    for item in history_page:
        item.log_date = timezone.localdate(item.completion.completed_at) if history_view == 'executions' else item.period_start
    pagination_filters = request.GET.copy()
    pagination_filters.pop('page', None)
    board_groups = sorted(groups, key=lambda group: list(list_labels).index(group['frequency']))
    return render(request, 'routines.html', {'groups': groups, 'board_groups': board_groups, 'history': history_page,
        'pending_count': sum(group['pending'] for group in groups),
        'history_view': history_view, 'execution_filters': execution_filters, 'execution_years': execution_years,
        'months': range(1, 13), 'days': range(1, 32), 'pagination_filters': pagination_filters.urlencode(),
        'selected_date': selected, 'history_frequency':frequency, 'history_status':history_status, 'frequencies':Routine.PERIODS,
        'audit_since':Routine.objects.aggregate(start=Min('audit_started_on'))['start'],
        'corrections':RoutineCompletion.objects.filter(voided_at__isnull=False).select_related('completed_by', 'voided_by')[:20],
        'inactive': Routine.objects.filter(active=False, deleted_at__isnull=True)})

@login_required
@transaction.atomic
def routine_edit(request, pk=None):
    instance = get_object_or_404(Routine, pk=pk, deleted_at__isnull=True) if pk else None
    if instance and not instance.active and not request.user.is_superuser:
        raise PermissionDenied
    previous_active = instance.active if instance else None
    if instance:
        sync_routine(instance.pk)
        instance.refresh_from_db()
    form = RoutineForm(request.POST or None, instance=instance)
    if not request.user.is_superuser:
        form.fields.pop('active')
    if instance and (instance.completions.exists() or instance.periods.exists()):
        form.fields['frequency'].disabled = True
        form.fields['frequency'].help_text = 'Frequência preservada para manter a auditoria dos períodos. Desative e cadastre outra tarefa para mudar o período.'
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            saved = form.save()
            if previous_active is False and saved.active:
                saved.active_since = timezone.localdate()
                saved.generated_through = None
                saved.save(update_fields=['active_since', 'generated_through'])
                RoutinePeriod.objects.filter(routine=saved, period_start=saved.period_start(), completion__isnull=True).update(cancelled_at=None, cancelled_by=None)
                log(request, 'Rotina reativada', f'{saved.title} | {saved.period_start()}')
            sync_routine(saved.pk)
            if previous_active and not saved.active:
                RoutinePeriod.objects.filter(routine=saved, period_start=saved.period_start(), completion__isnull=True).update(cancelled_at=timezone.now(), cancelled_by=request.user)
                log(request, 'Rotina desativada; período pendente cancelado', f'{saved.title} | {saved.period_start()}')
            log(request, 'Rotina salva', saved.title)
        return redirect('routines')
    return render(request, 'routine_form.html', {'form': form, 'routine': instance,
        'title': 'Editar rotina' if pk else 'Criar rotina', 'back': 'routines'})


@administrator
@require_POST
@transaction.atomic
def routine_delete(request, pk):
    routine = get_object_or_404(Routine, pk=pk, deleted_at__isnull=True)
    if routine.active:
        sync_routine(routine.pk)
        routine.periods.filter(period_start=routine.period_start(), completion__isnull=True).update(
            cancelled_at=timezone.now(), cancelled_by=request.user)
    routine.active = False
    routine.deleted_at = timezone.now()
    routine.save(update_fields=['active', 'deleted_at'])
    log(request, 'Rotina excluída', f'{routine.title} | ID {routine.pk}')
    messages.success(request, 'Rotina excluída. O histórico foi preservado.')
    return redirect('routines')

@login_required
@require_POST
def routine_toggle(request, pk):
    with transaction.atomic():
        routine = get_object_or_404(Routine, pk=pk, active=True)
        period = routine.period_start()
        if request.POST.get('period') and request.POST['period'] != period.isoformat():
            messages.error(request, 'O período mudou. Confira a rotina atual antes de marcar ou desfazer o OK.')
            return redirect('routines')
        sync_routine(routine.pk)
        audit_period = RoutinePeriod.objects.get(routine=routine, period_start=period)
        if request.POST.get('action') == 'undo':
            completion = RoutineCompletion.objects.filter(routine=routine, period_start=period, voided_at__isnull=True).first()
            if completion:
                if completion.completed_by_id != request.user.pk and not request.user.is_superuser:
                    raise PermissionDenied
                audit_period.completion = None
                audit_period.save(update_fields=['completion'])
                completion.voided_at = timezone.now()
                completion.voided_by = request.user
                completion.save(update_fields=['voided_at', 'voided_by'])
                log(request, 'OK de rotina desfeito', f'{routine.title} | {period}')
        else:
            completion, created = RoutineCompletion.objects.get_or_create(routine=routine, period_start=period, voided_at__isnull=True, defaults={'completed_by': request.user, 'title_snapshot': routine.title, 'frequency_snapshot': routine.frequency})
            if audit_period.completion_id != completion.pk:
                audit_period.completion = completion
                audit_period.save(update_fields=['completion'])
            if created:
                log(request, 'Rotina concluída', f'{routine.title} | {period}')
    return redirect('routines')

@administrator
def technicians(request):
    return render(request, 'technicians.html', {'technicians': get_user_model().objects.order_by('username')})

@administrator
def technician_edit(request, pk=None):
    user = get_object_or_404(get_user_model(), pk=pk) if pk else None
    form = TechnicianEditForm(request.POST or None, instance=user) if pk else TechnicianCreateForm(request.POST or None)
    password_form = OptionalSetPasswordForm(user, request.POST or None) if pk else None
    if user and user.is_superuser:
        form.fields['is_active'].disabled = True
        form.fields['is_active'].help_text = 'Administradores são gerenciados pelo comando de manutenção do servidor.'
    if request.method == 'POST' and form.is_valid() and (not password_form or password_form.is_valid()):
        with transaction.atomic():
            saved = form.save()
            if pk is None:
                group, _ = Group.objects.get_or_create(name='Técnicos do painel')
                group.permissions.add(*Permission.objects.filter(content_type__app_label='panel',
                    codename__in=('add_person', 'delete_person', 'view_equipment',
                                  'add_equipment', 'change_equipment', 'delete_equipment')))
                saved.groups.add(group)
            if password_form and password_form.cleaned_data.get('new_password1'):
                password_form.save()
                if saved.pk == request.user.pk:
                    update_session_auth_hash(request, saved)
            log(request, 'Conta técnica salva', saved.username)
        messages.success(request, 'Conta salva. Técnicos não podem administrar usuários.')
        return redirect('technicians')
    return render(request, 'form.html', {'form': form, 'password_form': password_form, 'title': 'Editar técnico' if pk else 'Cadastrar técnico', 'back': 'technicians'})

@login_required
def password_change(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        log(request, 'Senha alterada')
        messages.success(request, 'Senha alterada.')
        return redirect('dashboard')
    return render(request, 'form.html', {'form': form, 'title': 'Alterar minha senha', 'back': 'dashboard'})

@login_required
def tickets(request):
    from .connector_config import effective, saved
    cfg = effective("osticket")
    sync = SyncState.objects.filter(key="osticket").first()
    items = Ticket.objects.all()
    state = request.GET.get('state', 'all')
    if state in ['open', 'closed', 'archived']:
        items = items.filter(state=state)
    else:
        state = 'all'
    query = request.GET.get('q', '').strip()[:120]
    if query:
        items = items.filter(Q(number__icontains=query) | Q(subject__icontains=query) | Q(requester__icontains=query))
    assignee = request.GET.get('assignee', '').strip()[:160]
    priority = request.GET.get('priority', '').strip()[:80]
    if assignee:
        items = items.filter(assigned_to=assignee)
    if priority:
        items = items.filter(priority=priority)
    date_form = DateRangeForm(request.GET)
    items = filter_dates(items, 'created_at', date_form)
    parsed = urlparse(cfg['OSTICKET_URL'])
    base_url = cfg['OSTICKET_URL'].rstrip('/') if parsed.scheme in ['https', 'http'] and parsed.netloc else ''
    if saved('osticket') is not None and (not sync or not sync.last_success):
        base_url = ''
    sla_filter = request.GET.get('sla', 'all')
    if sla_filter in ['healthy', 'warning', 'overdue', 'unknown']:
        items = [ticket for ticket in items if ticket.sla_status == sla_filter]
    else:
        sla_filter = 'all'
    return render(request, 'tickets.html', {'tickets': Paginator(items, 30).get_page(request.GET.get('page')), 'state': state, 'query': query, 'sla_filter': sla_filter, 'sla':ticket_summary(), 'sla_sync':SyncState.objects.filter(key='ticket-sla').first(), 'sync': SyncState.objects.filter(key='osticket').first(), 'configured': bool(cfg['OSTICKET_HOST']), 'base_url': base_url, 'date_form': date_form, 'assignee': assignee, 'priority': priority,
        'assignees': Ticket.objects.exclude(assigned_to='').values_list('assigned_to', flat=True).distinct().order_by('assigned_to'),
        'priorities': Ticket.objects.exclude(priority='').values_list('priority', flat=True).distinct().order_by('priority')})


@login_required
def stock(request):
    items = Equipment.objects.select_related('person').all()
    state = request.GET.get('state', 'stock')
    if state in dict(Equipment.STATES):
        items = items.filter(state=state)
    else:
        state = 'all'
    query = request.GET.get('q', '').strip()[:120]
    if query:
        items = items.filter(Q(description__icontains=query) | Q(specifications__icontains=query) | Q(components__icontains=query) | Q(asset_tag__icontains=query) | Q(serial_number__icontains=query) | Q(hostname__icontains=query) | Q(operating_system__icontains=query) | Q(person__name__icontains=query))
    discard = EquipmentMovement.objects.filter(equipment_id=OuterRef('pk'), destination='Descartado')
    items = items.annotate(discard_reason=Subquery(discard.values('note')[:1]))
    totals = dict(Equipment.objects.values('state').annotate(n=Sum('quantity')).values_list('state', 'n'))
    maximum = max(totals.values(), default=1) or 1
    chart = [{'label':label, 'total':totals.get(key,0), 'percent':round(totals.get(key,0)*100/maximum)} for key,label in Equipment.STATES]
    active = Equipment.objects.exclude(state__in=('retired', *Equipment.FINAL_STATES))
    value = active.aggregate(total=Sum(ExpressionWrapper(F('quantity') * F('unit_cost'), output_field=DecimalField(max_digits=18, decimal_places=2))))['total']
    return render(request, 'stock.html', {'items':Paginator(items,30).get_page(request.GET.get('page')), 'state':state, 'states':Equipment.STATES,
        'query':query, 'chart':chart, 'stock_count':totals.get('stock',0), 'total_value':value,
        'priced_count':active.filter(unit_cost__isnull=False).count(),
        'unpriced_count':active.filter(unit_cost__isnull=True).count(),
        'history':EquipmentMovement.objects.select_related('actor')[:20]})


@login_required
def stock_edit(request, pk=None):
    item = get_object_or_404(Equipment, pk=pk) if pk else Equipment(state='stock')
    if item.is_final:
        raise PermissionDenied
    if item.person_id:
        return redirect('person_edit', pk=item.person_id)
    revision = item.updated_at.isoformat() if pk else ''
    form = StockEquipmentForm(request.POST or None, instance=item)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            previous = get_object_or_404(Equipment, pk=pk) if pk else None
            if previous and (previous.is_final or previous.updated_at.isoformat() != request.POST.get('revision')):
                form.add_error(None, 'Cadastro alterado por outro usuário. Reabra a página.')
            else:
                saved = form.save()
                if previous is None or previous.state != saved.state or previous.quantity != saved.quantity:
                    EquipmentMovement.objects.create(equipment=saved, description=saved.description, quantity=saved.quantity,
                        origin=previous.location if previous else 'Cadastro', destination=saved.location, actor=request.user, note='Cadastro/ajuste de estoque')
                log(request, 'Equipamento salvo', saved.description)
                return redirect('stock')
    return render(request, 'stock_form.html', {'form':form, 'revision':revision, 'title':'Editar equipamento' if pk else 'Cadastrar equipamento no estoque'})


@login_required
@require_http_methods(['GET', 'POST'])
def equipment_delete(request, pk, from_inventory=False):
    if not request.user.has_perm('panel.delete_equipment'):
        raise PermissionDenied
    if from_inventory:
        items = Equipment.objects.filter(state='assigned', person__isnull=False)
        back = 'inventory'
    else:
        items = Equipment.objects.all()
        back = 'stock'
    if request.method == 'GET':
        item = get_object_or_404(items, pk=pk)
        if item.is_final:
            raise PermissionDenied
        return render(request, 'equipment_delete.html', {'item': item, 'revision': item.updated_at.isoformat(), 'back': back})

    with transaction.atomic():
        item = get_object_or_404(items.select_for_update(), pk=pk)
        if item.is_final:
            raise PermissionDenied
        if item.updated_at.isoformat() != request.POST.get('revision'):
            return render(request, 'equipment_delete.html', {
                'item': item, 'revision': item.updated_at.isoformat(), 'back': back,
                'error': 'O equipamento mudou. Confira os dados antes de confirmar a exclusão.',
            }, status=409)
        EquipmentMovement.objects.create(description=item.description, quantity=item.quantity,
            origin=item.location, destination='Excluído', note='Exclusão do cadastro do equipamento', actor=request.user)
        if item.person_id:
            Person.objects.filter(pk=item.person_id).update(updated_at=timezone.now())
        log(request, 'Equipamento excluído', item.description)
        item.delete()

    messages.success(request, 'Equipamento excluído. O histórico de movimentações foi preservado.')
    return redirect(back)


@login_required
@require_http_methods(['GET', 'POST'])
def equipment_move(request, pk, discard=False, return_pc=False):
    item = get_object_or_404(Equipment, pk=pk)
    if item.is_final or (return_pc and (item.kind != 'pc' or item.state != 'assigned')):
        raise PermissionDenied
    destination = 'discarded' if discard else ('stock' if item.person_id else 'assigned')
    form = EquipmentMoveForm(request.POST or None, initial={'quantity':item.quantity, 'state':destination, 'revision':item.updated_at.isoformat()})
    if discard or return_pc:
        form.fields['state'].disabled = True
        del form.fields['person']
    if return_pc:
        form.fields['quantity'].disabled = True
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            current = get_object_or_404(Equipment.objects.select_for_update(), pk=pk)
            quantity = form.cleaned_data['quantity']
            if current.is_final or current.updated_at.isoformat() != form.cleaned_data['revision']:
                form.add_error(None, 'Este equipamento foi alterado. Reabra a movimentação.')
            elif quantity > current.quantity:
                form.add_error('quantity', 'Quantidade maior que a disponível.')
            elif quantity < current.quantity and (current.serial_number or current.asset_tag):
                form.add_error('quantity', 'Para dividir um lote, separe primeiro os patrimônios/séries individuais.')
            elif current.state == form.cleaned_data['state'] and current.person_id == (form.cleaned_data['person'].pk if form.cleaned_data.get('person') else None):
                form.add_error(None, 'Selecione um destino diferente do atual.')
            else:
                origin = current.location
                previous_person_id = current.person_id
                if quantity < current.quantity:
                    current.quantity -= quantity
                    current.save()
                    current.pk = None
                    current.quantity = quantity
                current.state = form.cleaned_data['state']
                current.person = form.cleaned_data.get('person')
                current.save()
                affected_people = {pk for pk in (previous_person_id, current.person_id) if pk is not None}
                Person.objects.filter(pk__in=affected_people).update(updated_at=timezone.now())
                EquipmentMovement.objects.create(equipment=current, description=current.description, quantity=quantity,
                    origin=origin, destination=current.location, note=form.cleaned_data['note'], actor=request.user)
                log(request, 'Equipamento movimentado', f'{current.description}: {origin} → {current.location} ({quantity})')
                if return_pc:
                    messages.success(request, 'PC devolvido inteiro ao estoque. Você já pode cadastrar outro PC para esta pessoa.')
                    return redirect('person_edit', pk=previous_person_id)
                if current.state == 'discarded':
                    messages.success(request, 'Descarte registrado com o motivo informado.')
                    return redirect(reverse('stock', query={'state': 'discarded'}))
                messages.success(request, 'Movimentação registrada; histórico preservado.')
                return redirect('stock')
    title = f'Movimentar {item.description}'
    submit_label = 'Registrar movimentação'
    description = ''
    if discard:
        title = f'Enviar para descarte: {item.description}'
        submit_label = 'Confirmar descarte'
    elif return_pc:
        title = f'Devolver PC inteiro: {item.description}'
        submit_label = 'Confirmar devolução'
        description = 'O PC voltará ao estoque com todas as peças e ficará sem responsável.'
    return render(request, 'form.html', {'form':form, 'title':title, 'description':description,
        'back':'inventory' if return_pc else 'stock', 'submit_label':submit_label})


@login_required
@require_http_methods(['GET', 'POST'])
def equipment_disassemble(request, pk):
    if request.method == 'GET':
        item = get_object_or_404(Equipment, pk=pk)
        if not item.can_disassemble:
            raise PermissionDenied
        return render(request, 'equipment_disassemble.html', {'item': item, 'revision': item.updated_at.isoformat()})

    with transaction.atomic():
        item = get_object_or_404(Equipment.objects.select_for_update(), pk=pk)
        if not item.can_disassemble:
            raise PermissionDenied('Só é possível separar um PC completo com peças cadastradas que esteja no estoque.')
        if item.updated_at.isoformat() != request.POST.get('revision'):
            return render(request, 'equipment_disassemble.html', {'item': item, 'revision': item.updated_at.isoformat(),
                'error': 'O PC mudou. Confira as peças atuais antes de confirmar.'}, status=409)

        item.state = 'disassembled'
        item.save(update_fields=['state', 'updated_at'])
        source = f'PC #{item.pk} · {item.description}'[:160]
        for component in item.component_details:
            kind = component['type']
            if kind == 'storage':
                prefix = component['family'].split(' ', 1)[0]
                kind = {'SSD': 'ssd', 'HD': 'hd'}.get(prefix, 'storage')
            detail = ' · '.join(value for value in (component['family'], component['capacity'], component['model']) if value)
            detail = detail or component['label']
            part = Equipment.objects.create(kind=kind, state='stock', description=detail[:160],
                specifications=component['model'] if len(detail) > 160 else '', quantity=component['quantity'])
            EquipmentMovement.objects.create(equipment=part, description=part.description, quantity=part.quantity,
                origin=source, destination=part.location, note='Peça separada de um PC completo', actor=request.user)
        EquipmentMovement.objects.create(equipment=item, description=item.description, quantity=1,
            origin='Em estoque', destination=item.location, note='Componentes cadastrados como itens avulsos no estoque', actor=request.user)
        log(request, 'PC desmontado', source)
    messages.success(request, 'Peças adicionadas ao estoque. O PC e seu histórico ficaram registrados como Desmontado.')
    return redirect('stock')


@login_required
def improvements(request):
    items = Improvement.objects.all()
    query = request.GET.get('q', '').strip()[:120]
    state = request.GET.get('state', 'all')
    if query:
        items = items.filter(Q(title__icontains=query) | Q(description__icontains=query) | Q(area__icontains=query))
    if state in dict(Improvement.STATES):
        items = items.filter(state=state)
    else:
        state = 'all'
    totals = dict(Improvement.objects.exclude(state='done').values('priority').annotate(n=Count('pk')).values_list('priority','n'))
    maximum = max(totals.values(),default=1) or 1
    chart = [{'label':label, 'total':totals.get(key,0), 'percent':round(totals.get(key,0)*100/maximum)} for key,label in Improvement.PRIORITIES]
    return render(request, 'improvements.html', {'items':Paginator(items,30).get_page(request.GET.get('page')), 'states':Improvement.STATES, 'state':state, 'query':query, 'chart':chart})


@login_required
def improvement_edit(request, pk=None):
    item = get_object_or_404(Improvement,pk=pk) if pk else Improvement(created_by=request.user)
    form = ImprovementForm(request.POST or None,instance=item)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            saved = form.save()
            log(request,'Melhoria salva',saved.title)
        return redirect('improvements')
    return render(request,'form.html',{'form':form,'title':'Editar melhoria' if pk else 'Registrar melhoria futura','back':'improvements'})


@administrator
@require_POST
def improvement_delete(request,pk):
    with transaction.atomic():
        item = get_object_or_404(Improvement,pk=pk)
        log(request,'Melhoria removida',item.title)
        item.delete()
    return redirect('improvements')


@login_required
def monitoring(request):
    from .connector_config import effective
    cfg = effective('monitoring')
    return render(request, 'monitoring.html', {'summary':monitor_summary(), 'sync':SyncState.objects.filter(key='monitoring').first(),
        'configured':bool(cfg['KUMA_STATUS_URL']), 'admin_url':cfg['KUMA_ADMIN_URL']})

@administrator
def audit(request):
    items = AuditEvent.objects.select_related('actor')
    actor = request.GET.get('actor', '').strip()[:150]
    query = request.GET.get('q', '').strip()[:120]
    if actor:
        items = items.filter(actor__username=actor)
    if query:
        items = items.filter(Q(action__icontains=query) | Q(detail__icontains=query))
    date_form = DateRangeForm(request.GET)
    items = filter_dates(items, 'created_at', date_form)
    return render(request, 'audit.html', {'events': Paginator(items, 50).get_page(request.GET.get('page')),
        'actor': actor, 'query': query, 'date_form': date_form,
        'actors': get_user_model().objects.filter(pk__in=AuditEvent.objects.values('actor_id')).values_list('username', flat=True).distinct().order_by('username')})

@administrator
def branding_edit(request):
    instance = Branding.objects.first() or Branding()
    form = BrandingForm(request.POST if request.method == 'POST' else None, request.FILES or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            form.save()
            log(request, 'Identidade visual atualizada')
        messages.success(request, 'Identidade visual salva.')
        return redirect('branding')
    return render(request, 'branding_form.html', {'form': form})

def branding_logo(request):
    instance = Branding.objects.first()
    if not instance or not instance.logo_data:
        raise Http404
    return HttpResponse(bytes(instance.logo_data), content_type='image/png')

@login_required
def quick_links(request):
    query = request.GET.get('q', '').strip()[:120]
    items = QuickLink.objects.all()
    if query:
        items = items.filter(Q(name__icontains=query) | Q(category__icontains=query) | Q(description__icontains=query))
    return render(request, 'links.html', {'links': items, 'query': query})

@login_required
def link_edit(request, pk=None):
    instance = get_object_or_404(QuickLink, pk=pk) if pk else None
    form = QuickLinkForm(request.POST if request.method == 'POST' else None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            saved = form.save()
            log(request, 'Link salvo', saved.name)
        return redirect('links')
    return render(request, 'form.html', {'form': form, 'title': 'Editar link' if pk else 'Cadastrar link', 'back': 'links'})

@administrator
@require_POST
def link_delete(request, pk):
    with transaction.atomic():
        instance = get_object_or_404(QuickLink, pk=pk)
        log(request, 'Link removido', instance.name)
        instance.delete()
    return redirect('links')

@login_required
def knowledge(request):
    query = request.GET.get('q', '').strip()[:120]
    category = request.GET.get('category', '')[:160]
    items = KnowledgeArticle.objects.all()
    if query:
        items = items.filter(Q(title__icontains=query) | Q(body__icontains=query))
    if category:
        items = items.filter(category=category)
    return render(request, 'knowledge.html', {'articles': Paginator(items, 20).get_page(request.GET.get('page')), 'query': query, 'category': category, 'categories': KnowledgeArticle.objects.values_list('category', flat=True).distinct().order_by('category'), 'sync': SyncState.objects.filter(key='knowledge').first(), 'configured': bool(settings.OSTICKET_HOST)})

@login_required
def knowledge_detail(request, pk):
    article = get_object_or_404(KnowledgeArticle, pk=pk)
    parsed = urlparse(settings.OSTICKET_URL)
    base_url = settings.OSTICKET_URL.rstrip('/') if parsed.scheme in ['http', 'https'] and parsed.netloc else ''
    source_path = '/kb/faq.php?id=' if article.public else '/scp/faq.php?id='
    return render(request, 'knowledge_detail.html', {'article': article, 'source_url': f'{base_url}{source_path}{article.external_id}' if base_url else ''})
