"""Calendário de backup. Os horários são interpretados no fuso da instalação."""
import calendar
from datetime import datetime, timedelta
from django.utils import timezone

WEEKDAYS = [(str(i), name) for i, name in enumerate(
    ('Segunda','Terça','Quarta','Quinta','Sexta','Sábado','Domingo'))]


def matches(job, day):
    mode = job.schedule_mode
    if mode == 'daily':
        return True
    if mode == 'weekly':
        return day.weekday() in (job.schedule_weekdays or [0])
    if mode == 'fortnightly':
        return bool(job.schedule_anchor and day >= job.schedule_anchor and
                    (day - job.schedule_anchor).days % 14 == 0)
    if mode == 'monthly':
        # O dia 31 em um mês curto vira o último dia daquele mês.
        return day.day == min(job.schedule_monthday, calendar.monthrange(day.year, day.month)[1])
    return False


def occurrence(job, now, future=False):
    """Retorna o próximo horário ou o último horário previsto sem gerar duplicatas."""
    if job.schedule_mode == 'interval':
        return None
    local = timezone.localtime(now)
    day = local.date()
    if future and job.schedule_mode == 'fortnightly' and job.schedule_anchor and job.schedule_anchor > day:
        day = job.schedule_anchor
    step = 1 if future else -1
    for offset in range(370):
        candidate = day + timedelta(days=offset*step)
        if not matches(job, candidate):
            continue
        instant = timezone.make_aware(datetime.combine(candidate, job.schedule_time), local.tzinfo)
        if job.schedule_since and instant < job.schedule_since:
            if not future:
                return None
            continue
        if (instant > now if future else instant <= now):
            return instant
    return None


def due(job, now, last_success):
    if job.schedule_mode == 'interval':
        return not last_success or last_success <= now-timedelta(hours=job.frequency_hours)
    expected = occurrence(job, now)
    return bool(expected and (not last_success or last_success < expected))


def next_run(job, now, last_success):
    if job.schedule_mode == 'interval':
        return (last_success + timedelta(hours=job.frequency_hours)) if last_success else now
    return occurrence(job, now, future=True)
