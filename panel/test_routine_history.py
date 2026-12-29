from datetime import date, datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import AuditEvent, Routine, RoutineCompletion
from .routine_history import sync_all, sync_routine


@override_settings(SECURE_SSL_REDIRECT=False)
class RoutineAuditTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('audit-admin', password='Test-password-834!')
        self.client.force_login(self.admin)

    def routine(self, frequency='daily', start=date(2026, 10, 15)):
        return Routine.objects.create(title='Verificar backup', frequency=frequency,
                                      audit_started_on=start, active_since=start)

    def test_only_admin_can_delete_routine_over_csrf_protected_post(self):
        routine = self.routine(start=timezone.localdate())
        url = reverse('routine_delete', args=[routine.pk])
        edit_url = reverse('routine_edit', args=[routine.pk])
        self.assertContains(self.client.get(edit_url), 'Excluir rotina')
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.admin)
        self.assertEqual(csrf_client.post(url).status_code, 403)
        technician = get_user_model().objects.create_user('routine-delete-tech')
        self.client.force_login(technician)
        self.assertNotContains(self.client.get(edit_url), 'Excluir rotina')
        self.assertEqual(self.client.post(url).status_code, 403)
        routine.refresh_from_db()
        self.assertTrue(routine.active)
        self.assertIsNone(routine.deleted_at)

    def test_delete_hides_routine_but_preserves_executions_and_cancels_open_period(self):
        start = date(2026, 10, 15)
        routine = self.routine(start=start)
        toggle_url = reverse('routine_toggle', args=[routine.pk])
        delete_url = reverse('routine_delete', args=[routine.pk])
        with patch('django.utils.timezone.localdate', return_value=start):
            self.assertRedirects(self.client.post(toggle_url), reverse('routines'))
        today = start + timedelta(days=1)
        with patch('django.utils.timezone.localdate', return_value=today):
            self.assertRedirects(self.client.post(delete_url), reverse('routines'))
            routine.refresh_from_db()
            self.assertIsNotNone(routine.deleted_at)
            self.assertFalse(routine.active)
            self.assertEqual(routine.periods.get(period_start=start).status, 'done')
            pending = routine.periods.get(period_start=today)
            self.assertEqual(pending.status, 'cancelled')
            self.assertEqual(pending.cancelled_by, self.admin)
            self.assertContains(self.client.get(reverse('routines')), routine.title)
            self.assertNotContains(self.client.get(reverse('dashboard')), routine.title)
            self.assertEqual(self.client.get(reverse('routine_edit', args=[routine.pk])).status_code, 404)
            self.assertEqual(self.client.post(toggle_url).status_code, 404)
            self.assertEqual(self.client.post(delete_url).status_code, 404)
        self.assertEqual(AuditEvent.objects.filter(actor=self.admin, action='Rotina excluída').count(), 1)

    def test_missing_days_are_materialized_idempotently_after_downtime(self):
        routine = self.routine()
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 18)):
            sync_all()
            sync_all()
            self.assertEqual(routine.periods.count(), 4)
            self.assertEqual([p.status for p in routine.periods.order_by('period_start')],
                             ['missed', 'missed', 'missed', 'pending'])
            self.assertEqual(routine.periods.earliest('period_start').period_start, date(2026, 10, 15))

    def test_calendar_boundaries_and_leap_year(self):
        for frequency, start, today, expected_end in [
            ('monthly', date(2024, 2, 20), date(2024, 3, 1), date(2024, 2, 29)),
            ('monthly', date(2026, 12, 20), date(2027, 1, 1), date(2026, 12, 31)),
            ('annual', date(2026, 10, 15), date(2027, 1, 1), date(2026, 12, 31)),
            ('weekly', date(2026, 10, 18), date(2026, 10, 19), date(2026, 10, 18)),
        ]:
            with self.subTest(frequency=frequency, start=start):
                routine = self.routine(frequency, start)
                sync_routine(routine.pk, today)
                self.assertEqual(routine.periods.count(), 2)
                self.assertEqual(routine.periods.earliest('period_start').period_end, expected_end)

    def test_disable_and_reactivate_preserves_misses_and_skips_inactive_days(self):
        routine = self.routine()
        url = reverse('routine_edit', args=[routine.pk])
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 17)):
            self.assertEqual(self.client.post(url, {'title': routine.title, 'frequency': 'daily'}).status_code, 302)
        cancelled = routine.periods.get(period_start=date(2026, 10, 17))
        self.assertEqual(cancelled.cancelled_by, self.admin)
        self.assertIsNotNone(cancelled.cancelled_at)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 20)):
            sync_all()
            self.assertEqual(routine.periods.count(), 3)
            self.assertEqual(self.client.post(url, {'title': routine.title, 'frequency': 'daily', 'active': 'on'}).status_code, 302)
            self.assertEqual(routine.periods.count(), 4)
            self.assertEqual(routine.periods.get(period_start=date(2026, 10, 15)).status, 'missed')
            self.assertEqual(routine.periods.get(period_start=date(2026, 10, 17)).status, 'cancelled')
            self.assertEqual(routine.periods.get(period_start=date(2026, 10, 20)).status, 'pending')

    def test_title_changes_preserve_snapshots_and_frequency(self):
        routine = self.routine()
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 15)):
            response = self.client.post(reverse('routine_edit', args=[routine.pk]),
                                        {'title': 'Novo título', 'frequency': 'annual', 'active': 'on'})
            self.assertEqual(response.status_code, 302)
        routine.refresh_from_db()
        self.assertEqual(routine.frequency, 'daily')
        sync_routine(routine.pk, date(2026, 10, 16))
        self.assertEqual(routine.periods.get(period_start=date(2026, 10, 15)).title_snapshot, 'Verificar backup')
        self.assertEqual(routine.periods.get(period_start=date(2026, 10, 16)).title_snapshot, 'Novo título')

    def test_filters_contain_reference_day_and_keep_frequency_on_pagination(self):
        for frequency in ['daily', 'monthly', 'annual']:
            self.routine(frequency)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 11, 20)):
            response = self.client.get(reverse('routines'), {'view': 'periods', 'date': '2026-10-16', 'status': 'missed'})
            self.assertEqual(response.context['history'].paginator.count, 2)
            response = self.client.get(reverse('routines'), {'view': 'periods', 'frequency': 'daily', 'status': 'missed'})
            self.assertEqual(response.context['history_frequency'], 'daily')
            self.assertEqual(response.context['history'].paginator.count, 36)
            self.assertContains(response, 'frequency=daily&amp;status=missed#historico-rotinas')

    def test_legacy_executions_preserved_without_inventing_prior_misses(self):
        routine = self.routine('annual')
        old = RoutineCompletion.objects.create(routine=routine, period_start=date(2025, 1, 1),
            completed_by=self.admin, title_snapshot='Título antigo', frequency_snapshot='annual')
        sync_all(date(2026, 10, 15))
        self.assertEqual(routine.periods.count(), 2)
        period = routine.periods.get(completion=old)
        self.assertTrue(period.legacy_execution)
        self.assertEqual(period.title_snapshot, 'Título antigo')

    def test_execution_logs_filter_actual_local_date_instead_of_period(self):
        routine = self.routine('annual')
        completion = RoutineCompletion.objects.create(routine=routine, period_start=date(2026, 1, 1),
            completed_by=self.admin, title_snapshot=routine.title, frequency_snapshot='annual')
        # 01/11 in UTC is still 31/10 in São Paulo.
        RoutineCompletion.objects.filter(pk=completion.pk).update(
            completed_at=datetime(2026, 11, 1, 1, 30, tzinfo=datetime_timezone.utc))
        with patch('django.utils.timezone.localdate', wraps=timezone.localdate):
            response = self.client.get(reverse('routines'), {'year': '2026', 'month': '10', 'day': '31'})
            self.assertEqual(response.context['history'].paginator.count, 1)
            self.assertContains(response, 'Executadas em 31/10/2026')
            self.assertContains(response, '31/10/2026 22:30')
            self.assertContains(response, '01/01/2026')
            response = self.client.get(reverse('routines'), {'year': '2026', 'month': '11'})
            self.assertEqual(response.context['history'].paginator.count, 0)

    def test_execution_logs_exclude_voided_and_unfinished_and_keep_pagination_filters(self):
        routine = self.routine('annual')
        for day in range(1, 32):
            completion = RoutineCompletion.objects.create(routine=routine, period_start=date(2025, 1, day),
                completed_by=self.admin, title_snapshot='Execução anterior', frequency_snapshot='daily')
            RoutineCompletion.objects.filter(pk=completion.pk).update(
                completed_at=datetime(2026, 10, day, 12, tzinfo=datetime_timezone.utc))
        RoutineCompletion.objects.create(routine=routine, period_start=date(2024, 1, 1),
            completed_by=self.admin, title_snapshot='Desfeita', frequency_snapshot='annual',
            voided_at=timezone.now(), voided_by=self.admin)
        response = self.client.get(reverse('routines'), {'view': 'executions', 'year': '2026', 'month': '10'})
        self.assertEqual(response.context['history'].paginator.count, 31)
        self.assertContains(response, 'view=executions&amp;year=2026&amp;month=10#historico-rotinas')
        self.assertEqual(response.context['history'][0].log_date, date(2026, 10, 31))
        response = self.client.get(reverse('routines'), {'year': 'oops', 'month': '13', 'day': '0'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Filtro de data de execução inválido.')

    def test_stale_period_cannot_mark_or_undo(self):
        today = timezone.localdate()
        routine = self.routine(start=today)
        for action in ['done', 'undo']:
            self.client.post(reverse('routine_toggle', args=[routine.pk]),
                             {'period': (today - timedelta(days=1)).isoformat(), 'action': action})
        self.assertFalse(routine.completions.exists())
