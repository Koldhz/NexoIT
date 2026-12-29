from datetime import timedelta, datetime, time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import ServiceForm
from .models import Person, InventorySector, Equipment, Service, Routine, RoutineCompletion, RoutinePeriod, Ticket, AuditEvent
from .views import routine_rows


@override_settings(SECURE_SSL_REDIRECT=False)
class OperationalImprovementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tech = get_user_model().objects.create_user('operations-tech')
        cls.admin = get_user_model().objects.create_superuser('operations-admin', password=None)

    def setUp(self):
        self.client.force_login(self.tech)
        self.today = timezone.localdate()

    def completion(self, routine, period):
        return RoutineCompletion.objects.create(routine=routine, period_start=period,
            completed_by=self.tech, title_snapshot=routine.title, frequency_snapshot=routine.frequency)

    def ticket(self, number, day=None, **kwargs):
        instant = timezone.make_aware(datetime.combine(day or self.today, time(12)))
        return Ticket.objects.create(external_id=number, number=str(number), subject=f'Ticket {number}',
            requester='Synthetic', status='Aberto', state='open', created_at=instant, updated_at=instant, **kwargs)

    def test_routines_use_two_queries_and_prioritize_current_pending(self):
        for index in range(12):
            task = Routine.objects.create(title=f'Routine {index:02}', frequency='daily')
            self.completion(task, self.today - timedelta(days=1))
            if index < 8:
                self.completion(task, self.today)
        with self.assertNumQueries(2):
            rows = routine_rows()
            self.assertEqual(sum(not row['completion'] for row in rows), 4)
            self.assertTrue(all(not row['completion'] for row in rows[:4]))
            self.assertEqual(rows[-1]['completion'].completed_by.username, self.tech.username)
        response = self.client.get(reverse('dashboard'))
        self.assertTrue(all(not row['completion'] for row in response.context['routine_rows'][:4]))
        self.assertContains(response, 'Central de atenção')

    def test_inventory_sums_units_and_paginates_without_losing_filters(self):
        sector = InventorySector.objects.create(name='TI')
        people = [Person.objects.create(name=f'Pessoa {index:02}', sector=sector) for index in range(31)]
        Person.objects.create(name='Pessoa Outro', sector=InventorySector.objects.create(name='Outro'))
        Equipment.objects.create(person=people[0], kind='mouse', description='USB', quantity=4)
        Equipment.objects.create(person=people[0], kind='keyboard', description='USB', quantity=2)
        response = self.client.get(reverse('inventory'), {'q': 'Pessoa', 'department': 'TI'})
        self.assertEqual(response.context['people'].paginator.count, 31)
        self.assertEqual(len(response.context['people']), 30)
        self.assertContains(response, '6 equipamentos')
        self.assertContains(response, 'department=TI')
        page = self.client.get(reverse('inventory'), {'q': 'Pessoa', 'department': 'TI', 'page': 2})
        self.assertEqual(len(page.context['people']), 1)
        self.assertEqual(page.context['people'][0].name, 'Pessoa 30')

    def test_service_estimates_exclude_missing_periods_and_disabled(self):
        for name, cost, months, active in [('Monthly', '10', 1, True), ('Annual', '120', 12, True),
                ('Unknown', '900', None, True), ('Disabled', '999', 1, False)]:
            Service.objects.create(name=name, cost=cost, renewal_months=months, active=active, expires_on=self.today)
        Service.objects.create(name='No cost', renewal_months=1, expires_on=self.today)
        response = self.client.get(reverse('services'))
        self.assertEqual(response.context['monthly_cost'], Decimal('20'))
        self.assertEqual(response.context['annual_cost'], Decimal('240'))
        self.assertEqual(response.context['unestimated_count'], 2)
        self.assertEqual(response.context['total_cost'], Decimal('1030'))

    def test_service_filters_respect_warning_boundary_and_preserve_global_total(self):
        for name, days in [('Expired', -1), ('Soon', 10), ('Healthy', 11)]:
            Service.objects.create(name=name, provider='Provider', cost=10, warn_days=10,
                expires_on=self.today + timedelta(days=days))
        Service.objects.create(name='Disabled', provider='Provider', active=False, expires_on=self.today)
        response = self.client.get(reverse('services'), {'state': 'warning', 'provider': 'Provider', 'q': 'Soon'})
        self.assertEqual([item.name for item in response.context['services']], ['Soon'])
        self.assertEqual(response.context['total_cost'], Decimal('30'))

    def test_renewal_validation_and_database_constraint(self):
        data = {'name': 'Service', 'expires_on': self.today.isoformat(), 'warn_days': 30, 'cost': 10}
        self.assertTrue(ServiceForm(data=data).is_valid())
        form = ServiceForm(data={**data, 'renewal_months': 0})
        self.assertFalse(form.is_valid())
        self.assertIn('renewal_months', form.errors)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Service.objects.create(name='Invalid', expires_on=self.today, renewal_months=0)

    def test_ticket_filters_combine_assignee_priority_and_opening_dates(self):
        self.ticket(1, assigned_to='Ana', priority='Alta')
        self.ticket(2, assigned_to='Bia', priority='Alta')
        self.ticket(3, self.today - timedelta(days=1), assigned_to='Ana', priority='Alta')
        self.ticket(4, assigned_to='Ana', priority='Baixa')
        response = self.client.get(reverse('tickets'), {'assignee': 'Ana', 'priority': 'Alta',
            'start': self.today.isoformat(), 'end': self.today.isoformat()})
        self.assertEqual([item.number for item in response.context['tickets']], ['1'])

    def test_ticket_pagination_retains_all_filters_and_escapes_values(self):
        for number in range(31):
            self.ticket(number + 1, assigned_to='<script>bad</script>', priority='Alta')
        response = self.client.get(reverse('tickets'), {'assignee': '<script>bad</script>', 'priority': 'Alta', 'sla': 'unknown'})
        self.assertContains(response, 'priority=Alta')
        self.assertContains(response, 'sla=unknown')
        self.assertContains(response, '&lt;script&gt;bad&lt;/script&gt;')
        self.assertNotContains(response, '<script>bad</script>')

    def test_invalid_date_ranges_return_errors_and_no_results(self):
        self.ticket(1)
        for params in [{'start': 'nonsense'}, {'start': '2026-12-02', 'end': '2026-12-01'},
                       {'start': '2020-01-01', 'end': '2026-01-01'}]:
            response = self.client.get(reverse('tickets'), params)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['date_form'].errors)
            self.assertEqual(response.context['tickets'].paginator.count, 0)

    def test_audit_filters_keep_admin_boundary(self):
        AuditEvent.objects.create(actor=self.tech, action='Rotina concluída', detail='Synthetic')
        AuditEvent.objects.create(actor=self.admin, action='Rotina concluída', detail='Other')
        self.assertEqual(self.client.get(reverse('audit')).status_code, 403)
        self.client.force_login(self.admin)
        response = self.client.get(reverse('audit'), {'actor': self.tech.username, 'q': 'concluída',
            'start': self.today.isoformat(), 'end': self.today.isoformat()})
        self.assertEqual(response.context['events'].paginator.count, 1)
        self.assertEqual(response.context['events'][0].actor, self.tech)

    def test_indicators_count_closed_periods_and_distinct_ticket_dates(self):
        task = Routine.objects.create(title='Recorded', frequency='daily', active=False)
        for offset, status in [(1, 'done'), (2, 'missed'), (3, 'cancelled'), (4, 'legacy'), (0, 'current')]:
            day = self.today - timedelta(days=offset)
            RoutinePeriod.objects.create(routine=task, period_start=day, period_end=day,
                title_snapshot=task.title, frequency_snapshot='daily',
                completion=self.completion(task, day) if status == 'done' else None,
                cancelled_at=timezone.now() if status == 'cancelled' else None, legacy_execution=status == 'legacy')
        self.ticket(1, closed_at=timezone.now())
        self.ticket(2, self.today - timedelta(days=40), closed_at=timezone.now())
        response = self.client.get(reverse('indicators'), {'start': (self.today - timedelta(days=6)).isoformat(),
            'end': self.today.isoformat()})
        self.assertEqual(response.context['total'], 2)
        self.assertEqual(response.context['done'], 1)
        self.assertEqual(response.context['rate'], 50)
        self.assertEqual(response.context['opened'], 1)
        self.assertEqual(response.context['closed'], 2)
        self.assertEqual(sum(month['total'] for month in response.context['months']), 2)

    def test_indicators_empty_history_future_and_authentication(self):
        response = self.client.get(reverse('indicators'))
        self.assertIsNone(response.context['rate'])
        response = self.client.get(reverse('indicators'), {'start': self.today.isoformat(),
            'end': (self.today + timedelta(days=1)).isoformat()})
        self.assertFalse(response.context['valid'])
        self.client.logout()
        self.assertEqual(self.client.get(reverse('indicators')).status_code, 302)

    def test_read_only_refresh_regions_and_routine_executor_are_rendered(self):
        task = Routine.objects.create(title='Synthetic routine', frequency='monthly', scheduled_on=self.today)
        self.completion(task, task.period_start())
        response = self.client.get(reverse('routines'))
        self.assertContains(response, 'Somente pendentes')
        self.assertContains(response, 'Prevista:')
        self.assertContains(response, self.tech.username)
        for name in ['dashboard', 'tickets', 'monitoring']:
            response = self.client.get(reverse(name))
            self.assertContains(response, 'data-live-region=')
            self.assertContains(response, 'data-refresh-status')
