"""NexoIT device reports and asset operations. Reports never overwrite manual assets."""
import hashlib
import subprocess
import json
import re

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_http_methods

from .models import InventoryDevice, SoftwareLicense, AssetMaintenance, Equipment
from .views import administrator, log


from .agent_inventory import MAX_BODY, validate_report, display_hardware


@csrf_exempt
@require_POST
def report(request):
    if not request.is_secure():
        return JsonResponse({'error': 'https_required'}, status=400)
    auth = request.headers.get('Authorization', '')
    if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', auth):
        return JsonResponse({'error': 'unauthorized'}, status=401)
    digest = hashlib.sha256(auth[7:].encode()).hexdigest()
    if request.content_type != 'application/json':
        return JsonResponse({'error': 'json_required'}, status=415)
    try:
        length = int(request.META.get('CONTENT_LENGTH', '0'))
        if not 0 < length <= MAX_BODY:
            return JsonResponse({'error': 'invalid_size'}, status=413)
        raw = request.read(MAX_BODY + 1)
        if len(raw) != length:
            raise ValueError('Length mismatch')
        data = validate_report(json.loads(raw))
    except (ValueError, UnicodeError, RecursionError):
        return JsonResponse({'error': 'invalid_report'}, status=400)
    updated = InventoryDevice.objects.filter(token_hash=digest, active=True).update(hardware=data, last_seen=timezone.now())
    if updated != 1:
        return JsonResponse({'error': 'unauthorized'}, status=401)
    return JsonResponse({'ok': True})


@login_required
def devices(request):
    from datetime import timedelta
    items = Paginator(InventoryDevice.objects.all(), 40).get_page(request.GET.get('page'))
    cutoff = timezone.now()-timedelta(minutes=30)
    for item in items:
        item.recent = bool(item.last_seen and item.last_seen >= cutoff)
        item.display = display_hardware(item.hardware)
    return render(request, 'nexo_devices.html', {'items':items})


@login_required
def device_detail(request, pk):
    item=get_object_or_404(InventoryDevice,pk=pk)
    return render(request,'nexo_device_detail.html',{'item':item,'hardware':display_hardware(item.hardware)})


class LicenseForm(forms.ModelForm):
    class Meta:
        model = SoftwareLicense
        fields = ['name', 'vendor', 'seats', 'allocated', 'expires_on', 'notes']
        widgets = {'expires_on': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}


@login_required
def licenses(request):
    return render(request, 'nexo_licenses.html', {'items': Paginator(SoftwareLicense.objects.all(), 40).get_page(request.GET.get('page')), 'today': timezone.localdate()})


@administrator
@require_http_methods(['GET', 'POST'])
def license_edit(request, pk=None):
    item = get_object_or_404(SoftwareLicense, pk=pk) if pk is not None else None
    form = LicenseForm(request.POST if request.method == 'POST' else None, instance=item)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            obj = form.save()
            log(request, 'Licença salva', f'ID {obj.pk}')
        return redirect('licenses')
    return render(request, 'form.html', {'form': form, 'title': 'Licença de software', 'back': 'licenses'})


class MaintenanceForm(forms.ModelForm):
    class Meta:
        model = AssetMaintenance
        fields = ['equipment', 'title', 'due_on', 'notes']
        widgets = {'due_on': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['equipment'].queryset = Equipment.objects.exclude(state__in=Equipment.FINAL_STATES)
        self.fields['equipment'].required = True
        self.fields['equipment'].label_from_instance = lambda item: f'#{item.pk} - {item.description} ({item.asset_tag or item.hostname or item.location})'


@login_required
def maintenance(request):
    return render(request, 'nexo_maintenance.html', {'items': Paginator(AssetMaintenance.objects.select_related('equipment', 'completed_by'), 40).get_page(request.GET.get('page')), 'today': timezone.localdate()})


@login_required
@require_http_methods(['GET', 'POST'])
def maintenance_new(request):
    form = MaintenanceForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            item = form.save(commit=False)
            asset = get_object_or_404(Equipment.objects.exclude(state__in=Equipment.FINAL_STATES), pk=item.equipment_id)
            item.equipment_label = f'{asset.description} ({asset.asset_tag or asset.hostname or asset.pk})'
            item.warranty_until = asset.warranty_until
            item.save()
            log(request, 'Manutenção cadastrada', f'ID {item.pk}')
        return redirect('maintenance')
    return render(request, 'form.html', {'form': form, 'title': 'Agendar manutenção', 'back': 'maintenance'})


@login_required
@require_POST
def maintenance_complete(request, pk):
    with transaction.atomic():
        item = get_object_or_404(AssetMaintenance, pk=pk)
        if AssetMaintenance.objects.filter(pk=item.pk, completed_at__isnull=True).update(completed_at=timezone.now(), completed_by=request.user):
            log(request, 'Manutenção concluída', f'ID {item.pk}')
    return redirect('maintenance')


@login_required
def asset_label(request, pk):
    item = get_object_or_404(Equipment, pk=pk)
    from .qr_render import available
    return render(request, 'nexo_asset_label.html', {'item': item, 'qr_available': available()})


@login_required
def asset_qr(request, pk):
    item = get_object_or_404(Equipment, pk=pk)
    from .qr_render import render_png
    try:
        output = render_png(request.build_absolute_uri(reverse('asset_label', args=[item.pk])))
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        return HttpResponse('Gerador QR indisponível.', status=503, content_type='text/plain; charset=utf-8')
    return HttpResponse(output, content_type='image/png')
