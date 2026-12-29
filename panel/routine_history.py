"""Materialize expected routine periods, including those with no execution."""
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from .models import Routine, RoutineCompletion, RoutinePeriod


def next_period(start, frequency):
    if frequency == 'annual':
        return start.replace(year=start.year + 1, month=1, day=1)
    if frequency == 'monthly':
        return start.replace(year=start.year + 1, month=1, day=1) if start.month == 12 else start.replace(month=start.month + 1, day=1)
    return start + timedelta(days=7 if frequency == 'weekly' else 1)


@transaction.atomic
def sync_routine(routine_id, today=None):
    today = today or timezone.localdate()
    routine = Routine.objects.get(pk=routine_id)
    if not routine.active or routine.active_since > today:
        return
    current = routine.period_start(today)
    if routine.generated_through and routine.generated_through >= current:
        return
    start = next_period(routine.generated_through, routine.frequency) if routine.generated_through else routine.period_start(routine.active_since)
    while start <= current:
        end = next_period(start, routine.frequency) - timedelta(days=1)
        completion = RoutineCompletion.objects.filter(routine=routine, period_start=start, voided_at__isnull=True).first()
        period, _ = RoutinePeriod.objects.get_or_create(routine=routine, period_start=start, defaults={
            'period_end':end, 'title_snapshot':routine.title, 'description_snapshot':routine.description,
            'frequency_snapshot':routine.frequency, 'completion':completion})
        if completion and not period.completion_id:
            period.completion = completion
            period.save(update_fields=['completion'])
        routine.generated_through = start
        start = next_period(start, routine.frequency)
    if routine.generated_through:
        routine.save(update_fields=['generated_through'])


def sync_all(today=None):
    # Preserve verifiable older executions without inventing missing executions.
    for completion in RoutineCompletion.objects.filter(voided_at__isnull=True, audit_period__isnull=True).select_related('routine'):
        with transaction.atomic():
            completion = RoutineCompletion.objects.filter(pk=completion.pk, voided_at__isnull=True).select_related('routine').first()
            if not completion:
                continue
            period, _ = RoutinePeriod.objects.get_or_create(routine=completion.routine, period_start=completion.period_start, defaults={
                'period_end':next_period(completion.period_start, completion.frequency_snapshot) - timedelta(days=1),
                'title_snapshot':completion.title_snapshot, 'frequency_snapshot':completion.frequency_snapshot,
                'legacy_execution':completion.period_start < completion.routine.audit_started_on})
            if not period.completion_id:
                period.completion = completion
                period.save(update_fields=['completion'])
    for pk in Routine.objects.filter(active=True).values_list('pk', flat=True):
        sync_routine(pk, today)
