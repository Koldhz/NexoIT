from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .forms import RoutineForm
from .models import AuditEvent, Routine
from .routine_history import sync_routine


@override_settings(SECURE_SSL_REDIRECT=False)
class RoutineDateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser('routine-date-admin', password='synthetic-test-834!')
        cls.tech = get_user_model().objects.create_user('routine-date-tech', password='synthetic-test-834!')

    def test_create_monthly_and_annual_with_and_without_date(self):
        self.client.force_login(self.admin)
        for frequency in ('monthly', 'annual'):
            for value in ('', '31'):
                with self.subTest(frequency=frequency, value=value):
                    title = frequency + value
                    response = self.client.post(reverse('routine_new'), {
                        'title': title, 'frequency': frequency, 'scheduled_day': value, 'scheduled_month': '12' if frequency == 'annual' and value else '', 'active': 'on'})
                    self.assertEqual(response.status_code, 302)
                    task = Routine.objects.get(title=title)
                    self.assertEqual(task.scheduled_on, date(2000, 12 if frequency == 'annual' else 1, 31) if value else None)

    def test_existing_routine_can_add_then_remove_date_without_changing_history(self):
        self.client.force_login(self.admin)
        task = Routine.objects.create(title='Monthly test', frequency='monthly',
            active_since=date(2026, 9, 1), audit_started_on=date(2026, 9, 1))
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 16)):
            sync_routine(task.pk)
            before = list(task.periods.values())
            for value in ('20', ''):
                response = self.client.post(reverse('routine_edit', args=[task.pk]), {
                    'title': task.title, 'frequency': 'monthly', 'scheduled_day': value, 'active': 'on'})
                self.assertEqual(response.status_code, 302)
                task.refresh_from_db()
                self.assertEqual(task.scheduled_on, date(2000, 1, 20) if value else None)
                self.assertEqual(list(task.periods.values()), before)

    def test_calendar_clamps_month_end_and_leap_day(self):
        monthly = Routine(frequency='monthly', scheduled_on=date(2026, 1, 31))
        self.assertEqual(monthly.scheduled_date_for(date(2026, 2, 2)), date(2026, 2, 28))
        self.assertEqual(monthly.scheduled_date_for(date(2028, 2, 2)), date(2028, 2, 29))
        self.assertEqual(monthly.scheduled_date_for(date(2027, 1, 1)), date(2027, 1, 31))
        annual = Routine(frequency='annual', scheduled_on=date(2024, 2, 29))
        self.assertEqual(annual.scheduled_date_for(date(2026, 10, 1)), date(2026, 2, 28))
        self.assertEqual(annual.scheduled_date_for(date(2028, 1, 1)), date(2028, 2, 29))

    def test_invalid_day_month_and_partial_annual_rejected(self):
        for frequency, day, month in [('monthly','32',''), ('monthly','0',''),
                ('monthly','invalid',''), ('monthly','5','12'), ('annual','31','2'),
                ('annual','20',''), ('annual','','12'), ('annual','10','13'),
                ('daily','20',''), ('weekly','20','')]:
            with self.subTest(frequency=frequency, day=day, month=month):
                form = RoutineForm(data={'title':'Test','frequency':frequency,
                    'scheduled_day':day,'scheduled_month':month})
                self.assertFalse(form.is_valid())
        leap = RoutineForm(data={'title':'Leap','frequency':'annual','scheduled_day':'29','scheduled_month':'2'})
        self.assertTrue(leap.is_valid(), leap.errors)
        self.assertEqual(leap.save().scheduled_on, date(2000,2,29))
        for frequency in ('daily','weekly'):
            self.assertTrue(RoutineForm(data={'title':'Test','frequency':frequency}).is_valid())

    def test_edit_existing_full_date_initializes_day_and_month_without_year_input(self):
        for frequency in ('monthly','annual'):
            task=Routine(title='Existing',frequency=frequency,scheduled_on=date(2026,12,25))
            form=RoutineForm(instance=task)
            self.assertEqual(form.initial['scheduled_day'],25)
            self.assertEqual(form.initial.get('scheduled_month'),12 if frequency=='annual' else None)
            self.assertNotIn('scheduled_on', form.fields)
        self.client.force_login(self.admin)
        response=self.client.get(reverse('routine_new'))
        self.assertContains(response,'name="scheduled_day"')
        self.assertContains(response,'name="scheduled_month"')
        self.assertNotContains(response,'type="date"')
        self.assertNotContains(response,'name="scheduled_on"')

    def test_technician_creates_and_edits_weekly_routine_without_changing_periods(self):
        self.client.force_login(self.tech)
        data = {'title': 'Backup semanal', 'frequency': 'weekly', 'scheduled_weekday': '6'}
        with patch('django.utils.timezone.localdate', return_value=date(2026, 12, 31)):
            self.assertRedirects(self.client.post(reverse('routine_new'), data), reverse('routines'))
            task = Routine.objects.get(title=data['title'])
            self.assertTrue(task.active)
            self.assertEqual(task.scheduled_date, date(2027, 1, 3))
            before = list(task.periods.values())
            edit_url = reverse('routine_edit', args=[task.pk])
            response = self.client.get(edit_url)
            self.assertEqual(response.context['form'].initial['scheduled_weekday'], 6)
            self.assertNotContains(response, 'name="active"')
            self.assertRedirects(self.client.post(edit_url, {**data, 'scheduled_weekday': '0', 'active': ''}), reverse('routines'))
            task.refresh_from_db()
            self.assertTrue(task.active)
            self.assertEqual(task.scheduled_date, date(2026, 12, 28))
            self.assertEqual(list(task.periods.values()), before)
            response = self.client.get(reverse('routines'))
            self.assertContains(response, 'Prevista: 28/12/2026')
            self.assertRedirects(self.client.post(edit_url, {**data, 'scheduled_weekday': ''}), reverse('routines'))
            task.refresh_from_db()
            self.assertIsNone(task.scheduled_on)
        self.assertEqual(AuditEvent.objects.filter(actor=self.tech, action='Rotina salva').count(), 3)

    def test_protected_routine_writes_require_login_csrf_and_admin_for_inactive(self):
        task = Routine.objects.create(title='Inativa', frequency='weekly', active=False)
        data = {'title': 'Reativada', 'frequency': 'weekly', 'active': 'on'}
        for url in (reverse('routine_new'), reverse('routine_edit', args=[task.pk])):
            self.assertRedirects(self.client.post(url, data), f'{reverse("login")}?next={url}')
        self.client.force_login(self.tech)
        self.assertEqual(self.client.post(reverse('routine_edit', args=[task.pk]), data).status_code, 403)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.tech)
        self.assertEqual(csrf_client.post(reverse('routine_new'), data).status_code, 403)
        task.refresh_from_db()
        self.assertFalse(task.active)
        self.assertEqual(task.title, 'Inativa')
        self.assertEqual(Routine.objects.count(), 1)

    def test_weekday_rejects_invalid_values_and_other_frequencies(self):
        for frequency, weekday in [('weekly', '7'), ('weekly', '-1'), ('daily', '0'), ('monthly', '0'), ('annual', '0')]:
            with self.subTest(frequency=frequency, weekday=weekday):
                form = RoutineForm(data={'title': 'Backup', 'frequency': frequency, 'scheduled_weekday': weekday})
                self.assertFalse(form.is_valid())
                self.assertIn('scheduled_weekday', form.errors)

    def test_routine_cards_show_date_or_unscheduled(self):
        Routine.objects.create(title='With date', frequency='monthly', scheduled_on=date(2026, 1, 31))
        Routine.objects.create(title='Without date', frequency='annual')
        Routine.objects.create(title='Annual with date', frequency='annual', scheduled_on=date(2026,12,25))
        self.client.force_login(self.admin)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 10, 16)):
            response = self.client.get(reverse('routines'))
        self.assertContains(response, 'Todo dia 31')
        self.assertContains(response, 'Sem data definida')
        self.assertContains(response, 'Todo ano em 25/12')

    def test_frequency_lists_open_details_and_offer_ok_without_opening_dialog(self):
        from html.parser import HTMLParser

        class RoutineMarkup(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_dialog = False
                self.direct_ok = False
                self.details = False
                self.instructions_in_dialog = False

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'dialog':
                    self.in_dialog = True
                if tag == 'button' and attrs.get('aria-label') == 'Marcar OK: Backup diário':
                    self.direct_ok = not self.in_dialog
                if tag == 'button' and attrs.get('aria-haspopup') == 'dialog':
                    self.details = True

            def handle_endtag(self, tag):
                if tag == 'dialog':
                    self.in_dialog = False

            def handle_data(self, data):
                if 'Instruções reservadas ao modal' in data:
                    self.instructions_in_dialog = self.in_dialog

        task = Routine.objects.create(title='Backup diário', frequency='daily',
            description='Instruções reservadas ao modal')
        self.client.force_login(self.tech)
        response = self.client.get(reverse('routines'))
        self.assertEqual([g['frequency'] for g in response.context['board_groups']],
                         ['daily', 'weekly', 'monthly', 'annual'])
        markup = RoutineMarkup()
        markup.feed(response.content.decode())
        self.assertTrue(markup.direct_ok)
        self.assertTrue(markup.details)
        self.assertTrue(markup.instructions_in_dialog)
        self.assertContains(response, f'href="{reverse("routine_edit", args=[task.pk])}"')
        self.assertContains(response, f'href="{reverse("routine_new")}"')
        self.assertContains(response, '1 rotina em aberto neste período.')
        self.assertContains(self.client.get(reverse('dashboard')), '1 rotina em aberto neste período.')
        self.assertEqual(self.client.post(reverse('routine_toggle', args=[task.pk]),
            {'period': task.period_start().isoformat()}).status_code, 302)
        response = self.client.get(reverse('routines'))
        self.assertNotContains(response, 'rotina em aberto neste período.')
        self.assertNotContains(self.client.get(reverse('dashboard')), 'rotina em aberto neste período.')
        self.assertNotContains(response, 'aria-label="Marcar OK: Backup diário"')
        self.assertContains(response, 'Backup diário já concluída')
