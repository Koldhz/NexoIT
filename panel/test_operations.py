from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import Equipment, EquipmentMovement, Person, Ticket, ServiceMonitor, Improvement, SyncState


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class OperationsTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('administrator', password='example-Password-827!')
        self.client.force_login(self.admin)

    def test_stock_partial_transfer_preserves_quantity_and_rejects_stale_retry(self):
        person = Person.objects.create(name='Maria')
        item = Equipment.objects.create(kind='mouse', description='Mouse USB', quantity=5, state='stock')
        url = reverse('equipment_move', args=[item.pk])
        data = {'quantity':2, 'state':'assigned', 'person':person.pk, 'revision':item.updated_at.isoformat()}
        self.assertEqual(self.client.post(url, data).status_code,302)
        item.refresh_from_db()
        self.assertEqual(item.quantity,3)
        self.assertEqual(Equipment.objects.get(person=person).quantity,2)
        self.assertEqual(EquipmentMovement.objects.count(),1)
        response = self.client.post(url,data)
        self.assertContains(response,'Este equipamento foi alterado')
        self.assertEqual(EquipmentMovement.objects.count(),1)

    def test_person_removal_deletes_linked_equipment_but_preserves_history(self):
        person = Person.objects.create(name='Maria')
        item = Equipment.objects.create(person=person, kind='ssd', description='512 GB')
        self.client.post(reverse('person_delete',args=[person.pk]))
        self.assertFalse(Person.objects.filter(pk=person.pk).exists())
        self.assertFalse(Equipment.objects.filter(pk=item.pk).exists())
        event = EquipmentMovement.objects.get(destination='Excluído')
        self.assertEqual(event.origin, 'Maria')
        self.assertIsNone(event.equipment_id)
        self.assertEqual(event.actor, self.admin)

    def test_sla_boundary_closed_and_stale_source(self):
        now = timezone.now()
        item = Ticket.objects.create(external_id=1,number='1',subject='Teste',requester='Maria',status='Aberto',state='open',created_at=now,updated_at=now,
            due_at=now+timedelta(hours=3),sla_computed_at=now,remaining_work_seconds=7200)
        self.assertEqual(item.sla_status,'warning')
        item.remaining_work_seconds=7201
        self.assertEqual(item.sla_status,'healthy')
        item.due_at=now-timedelta(seconds=1)
        self.assertEqual(item.sla_status,'overdue')
        item.sla_computed_at=now-timedelta(minutes=4)
        self.assertEqual(item.sla_status,'unknown')
        item.state='closed'
        self.assertEqual(item.sla_status,'closed')

    @override_settings(OSTICKET_SLA_URL='http://osticket/api/painel-sla.php',OSTICKET_SLA_TOKEN='token')
    @patch('panel.management.commands.sync_ticket_sla.read_json')
    def test_failed_sla_import_preserves_cache_without_freshening_it(self, read):
        now=timezone.now()
        item=Ticket.objects.create(external_id=1,number='1',subject='Teste',requester='',status='Aberto',state='open',created_at=now,updated_at=now,due_at=now+timedelta(hours=8),sla_computed_at=now)
        read.side_effect=ValueError('invalid')
        with self.assertRaises(CommandError): call_command('sync_ticket_sla')
        item.refresh_from_db()
        self.assertEqual(item.sla_computed_at,now)
        self.assertTrue(SyncState.objects.get(key='ticket-sla').error)

    def test_monitor_staleness_and_operational_pages(self):
        item=ServiceMonitor.objects.create(external_id=1,name='<script>bad()</script>',status='up',checked_at=timezone.now()-timedelta(minutes=4))
        self.assertEqual(item.current_status,'unknown')
        Improvement.objects.create(title='Melhorar impressão',area='Escritório')
        Equipment.objects.create(state='stock',kind='keyboard',description='Teclado',quantity=2,unit_cost='100.00')
        for route in ['stock','stock_new','improvements','improvement_new','monitoring','dashboard','tickets']:
            self.assertEqual(self.client.get(reverse(route)).status_code,200,route)
        response=self.client.get(reverse('stock'))
        self.assertEqual(response.context['total_value'],200)
        response=self.client.get(reverse('monitoring'))
        self.assertContains(response,'&lt;script&gt;')
        self.client.logout()
        for route in ['stock','improvements','monitoring']:
            self.assertEqual(self.client.get(reverse(route)).status_code,302)
