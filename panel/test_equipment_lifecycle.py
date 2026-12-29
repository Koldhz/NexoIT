from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Equipment, EquipmentMovement, Person


@override_settings(SECURE_SSL_REDIRECT=False)
class EquipmentLifecycleTests(TestCase):
    def setUp(self):
        self.operator = get_user_model().objects.create_user('lifecycle-operator')
        self.client.force_login(self.operator)
        self.person = Person.objects.create(name='Pessoa de teste')
        self.components = [
            dict(type='ram', family='DDR4', model='', capacity='8 GB', quantity=2),
            dict(type='storage', family='SSD SATA', model='', capacity='240 GB', quantity=1),
            dict(type='other', family='', model='Peça especial ' * 24, capacity='', quantity=1),
        ]
        self.pc = Equipment.objects.create(person=self.person, kind='pc', description='Estação de teste',
            asset_tag='PC-TESTE', components=self.components, unit_cost='1800.00')

    def test_return_whole_then_separate_in_stock_once(self):
        separate = reverse('equipment_disassemble', args=[self.pc.pk])
        move = reverse('inventory_equipment_return', args=[self.pc.pk])
        listing = self.client.get(reverse('inventory_equipment_edit', args=[self.pc.pk]))
        self.assertContains(listing, move)
        self.assertContains(listing, 'Devolver ao estoque')
        self.assertEqual(self.client.get(separate).status_code, 403)
        self.assertEqual(self.client.post(separate, {'revision': self.pc.updated_at.isoformat()}).status_code, 403)
        self.assertEqual(self.client.get(move).status_code, 405)
        self.assertEqual(self.pc.person_id, self.person.pk)
        other = Person.objects.create(name='Outro responsável')
        self.assertRedirects(self.client.post(move, {'quantity': 0, 'state': 'assigned', 'person': other.pk,
            'revision': self.pc.updated_at.isoformat()}), reverse('inventory'))
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.state, 'stock')
        self.assertIsNone(self.pc.person_id)
        self.assertFalse(self.person.equipment.exists())
        self.assertFalse(other.equipment.exists())
        self.assertEqual(self.pc.movements.get().origin, self.person.name)
        self.assertEqual(self.pc.components, self.components)
        self.assertEqual(Equipment.objects.count(), 1)
        self.assertContains(self.client.get(reverse('stock')), 'Separar peças')
        self.assertContains(self.client.get(separate), 'Confirmar separação')
        self.assertEqual(self.client.post(separate, {'revision': 'old'}).status_code, 409)
        self.assertEqual(Equipment.objects.count(), 1)
        revision = {'revision': self.pc.updated_at.isoformat()}
        self.assertRedirects(self.client.post(separate, revision), reverse('stock'))
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.state, 'disassembled')
        self.assertEqual(self.pc.components, self.components)
        self.assertEqual(self.pc.asset_tag, 'PC-TESTE')
        parts = Equipment.objects.filter(state='stock')
        self.assertEqual(parts.get(kind='ram').quantity, 2)
        self.assertIn('240 GB', parts.get(kind='ssd').description)
        self.assertEqual(parts.get(kind='other').specifications, self.components[2]['model'])
        self.assertFalse(parts.exclude(asset_tag='', unit_cost=None).exists())
        self.assertEqual(self.pc.movements.first().destination, 'Desmontado')
        self.assertEqual(self.client.post(separate, revision).status_code, 403)
        self.assertEqual(parts.count(), 3)

    def test_discard_requires_reason_and_preserves_record_for_lookup(self):
        url = reverse('equipment_discard', args=[self.pc.pk])
        self.assertContains(self.client.get(reverse('stock'), {'state': 'assigned'}), url)
        self.assertContains(self.client.get(url), 'Confirmar descarte')
        original = self.pc.updated_at.isoformat()
        data = {'quantity': 1, 'state': 'stock', 'revision': original, 'note': '  '}
        self.assertContains(self.client.post(url, data), 'Informe o motivo do descarte')
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.state, 'assigned')
        reason = 'Placa-mãe com defeito'
        self.assertRedirects(self.client.post(url, {**data, 'note': reason}), reverse('stock') + '?state=discarded')
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.state, 'discarded')
        self.assertIsNone(self.pc.person_id)
        self.assertEqual(self.pc.components, self.components)
        self.assertEqual(self.pc.movements.get().note, reason)
        self.assertEqual(self.pc.movements.get().origin, self.person.name)
        self.assertNotContains(self.client.get(reverse('inventory')), self.pc.description)
        self.assertContains(self.client.get(reverse('stock'), {'state': 'discarded'}), reason)
        self.assertEqual(self.client.get(reverse('stock_edit', args=[self.pc.pk])).status_code, 403)
        self.assertEqual(self.client.post(url, {**data, 'note': reason}).status_code, 403)

    def test_csrf_and_login_required_and_stock_form_cannot_bypass_history(self):
        url = reverse('equipment_discard', args=[self.pc.pk])
        data = {'quantity': 1, 'revision': self.pc.updated_at.isoformat(), 'note': 'Defeito'}
        protected = Client(enforce_csrf_checks=True)
        self.client.logout()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        protected.force_login(self.operator)
        self.assertEqual(protected.post(url, data).status_code, 403)
        self.client.force_login(self.operator)
        response = self.client.post(reverse('stock_new'), {'kind': 'ssd', 'description': 'SSD inválido',
            'quantity': 1, 'state': 'discarded'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Equipment.objects.count(), 1)
        self.assertFalse(EquipmentMovement.objects.exists())
