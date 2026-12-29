from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase, override_settings, Client
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from .forms import StockEquipmentForm
from .models import Equipment, EquipmentMovement, Person
from .pc_components import legacy_suggestions


def component_data(rows, prefix=''):
    data = {prefix + 'components_present': '1'}
    for key in ['type', 'family', 'model', 'capacity', 'quantity']:
        data[prefix + 'components_' + key] = [row[key] for row in rows]
    return data


@override_settings(SECURE_SSL_REDIRECT=False)
class PCInventoryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('pc-test')
        self.client.force_login(self.user)
        self.rows = [
            {'type': 'cpu', 'family': 'Intel Core i5', 'model': 'i5-8400', 'capacity': '', 'quantity': 1},
            {'type': 'ram', 'family': 'DDR4', 'model': '', 'capacity': '8 GB', 'quantity': 2},
            {'type': 'storage', 'family': 'SSD SATA', 'model': '', 'capacity': '240 GB', 'quantity': 1},
        ]
        self.base = {'kind': 'pc', 'description': 'PC de teste', 'quantity': 1, 'state': 'stock', 'asset_tag': 'TEST-PC'}
        self.data = {**self.base, **component_data(self.rows)}

    def test_create_edit_search_and_move_pc_preserves_components(self):
        response = self.client.get(reverse('stock_new'))
        self.assertContains(response, 'DDR1')
        self.assertContains(response, 'Intel Core i5')
        self.assertNotContains(response, '<textarea')
        self.assertRedirects(self.client.post(reverse('stock_new'), self.data), reverse('stock'))
        pc = Equipment.objects.get(kind='pc')
        self.assertEqual(pc.components, self.rows)
        self.rows[1]['capacity'] = '16 GB'
        response = self.client.post(reverse('stock_edit', args=[pc.pk]), {**self.base,
            **component_data(self.rows), 'revision': pc.updated_at.isoformat()})
        self.assertRedirects(response, reverse('stock'))
        pc.refresh_from_db()
        self.assertContains(self.client.get(reverse('stock'), {'q': 'DDR4'}), pc.description)
        person = Person.objects.create(name='Pessoa de teste')
        for state, owner in [('assigned', person.pk), ('stock', '')]:
            self.assertRedirects(self.client.post(reverse('equipment_move', args=[pc.pk]), {
                'quantity': 1, 'state': state, 'person': owner, 'revision': pc.updated_at.isoformat(),
            }), reverse('stock'))
            pc.refresh_from_db()
            self.assertEqual(pc.components, self.rows)
            if owner:
                self.assertContains(self.client.get(reverse('inventory'), {'q': 'DDR4'}), pc.description)
        self.assertIsNone(pc.person)
        self.assertEqual(EquipmentMovement.objects.filter(equipment=pc).count(), 3)

    def test_inventory_uses_same_card_for_pc_and_individual_equipment(self):
        person = Person.objects.create(name='Layout test')
        Equipment.objects.create(person=person, kind='pc', state='assigned',
                                 description='PC completo', components=self.rows)
        Equipment.objects.create(person=person, kind='mouse', state='assigned',
                                 description='Mouse USB')
        response = self.client.get(reverse('inventory'))
        self.assertContains(response, '<li class="inventory-equipment-card">', count=2)
        self.assertContains(response, 'class="pc-component-details"', count=1)
        self.assertContains(response, 'Mouse USB')

    def test_old_configuration_is_suggested_but_preserved_exactly(self):
        original = 'i5 8400\n2× 8GB RAM DDR4\nSSD SATA240GB\nInformação adicional não padronizada'
        converted = self.rows + [dict(type='other', family='', model='Informação adicional não padronizada', capacity='', quantity=1)]
        self.assertEqual(legacy_suggestions(original), converted)
        pc = Equipment.objects.create(kind='pc', state='stock', description='PC anterior', specifications=original)
        response = self.client.get(reverse('stock_edit', args=[pc.pk]))
        self.assertEqual(response.context['form'].initial['components'], converted)
        self.assertContains(response, 'Informação adicional não padronizada')
        self.assertRedirects(self.client.post(reverse('stock_edit', args=[pc.pk]), {**self.base, **component_data(converted),
            'revision': pc.updated_at.isoformat(), 'specifications': 'tentativa de sobrescrita'}), reverse('stock'))
        pc.refresh_from_db()
        self.assertEqual(pc.specifications, original)
        self.assertEqual(pc.components, converted)
        self.assertRedirects(self.client.post(reverse('stock_edit', args=[pc.pk]), {**self.base,
            **component_data([]), 'revision': pc.updated_at.isoformat()}), reverse('stock'))
        pc.refresh_from_db()
        self.assertEqual(pc.specifications, original)

    def test_validation_rejects_mismatched_family_and_bad_quantity(self):
        for update in [{'family': 'DDR5'}, {'quantity': 0}, {'quantity': 129}, {'quantity': 'invalid'}, {'model': 'x' * 4001}]:
            rows = [{**self.rows[0], **update}]
            form = StockEquipmentForm(data={**self.base, **component_data(rows)})
            self.assertFalse(form.is_valid(), update)
            self.assertIn('components', form.errors)
        for rows in [[], self.rows * 9, [{**self.rows[1], 'capacity': ''}]]:
            form = StockEquipmentForm(data={**self.base, **component_data(rows)})
            self.assertFalse(form.is_valid())
        form = StockEquipmentForm(data={**self.data, 'quantity': 2})
        self.assertFalse(form.is_valid())

    def test_stale_text_form_cannot_overwrite_new_configuration(self):
        pc = Equipment.objects.create(kind='pc', state='stock', description='PC', components=self.rows)
        response = self.client.post(reverse('stock_edit', args=[pc.pk]), {**self.base,
            'specifications': 'old page', 'revision': pc.updated_at.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reabra o cadastro')
        pc.refresh_from_db()
        self.assertEqual(pc.components, self.rows)

    def test_custom_models_and_multiple_drives_are_supported(self):
        rows = self.rows + [{**self.rows[2], 'family': 'SSD NVMe', 'model': 'Modelo fora da lista', 'capacity': '2 TB'}]
        form = StockEquipmentForm(data={**self.base, **component_data(rows)})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().components, rows)

    def test_untrusted_model_is_escaped_and_failed_submission_keeps_input(self):
        rows = [{**self.rows[0], 'model': '<script>alert(1)</script>'}]
        response = self.client.post(reverse('stock_new'), {**self.base, **component_data(rows), 'quantity': 2})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertFalse(Equipment.objects.exists())
        Equipment.objects.create(kind='pc', state='stock', description='PC', components=rows)
        response = self.client.get(reverse('stock'))
        self.assertContains(response, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(response, '<script>alert(1)</script>')

    def test_unauthenticated_and_csrf_requests_cannot_create_pc(self):
        self.client.logout()
        response = self.client.post(reverse('stock_new'), self.data)
        self.assertEqual(response.status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('stock_new'), self.data).status_code, 403)
        self.assertFalse(Equipment.objects.exists())

    def test_stock_hides_investment_card_but_keeps_values(self):
        item = Equipment.objects.create(kind='mouse', state='stock', description='Mouse', unit_cost='25.00')
        response = self.client.get(reverse('stock'))
        self.assertNotContains(response, 'Investimento cadastrado')
        item.refresh_from_db()
        self.assertEqual(str(item.unit_cost), '25.00')


class PCConversionMigrationTests(TransactionTestCase):
    def test_migration_keeps_cpu_model_memory_units_and_original_text(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        try:
            previous = [('panel', '0013_equipment_pc_specifications')]
            executor.migrate(previous)
            old_apps = executor.loader.project_state(previous).apps
            original = 'i7 7700\n2x8GB RAM DDR4\nSSD SATA 240GB\nFonte especial 500W'
            old = old_apps.get_model('panel', 'Equipment').objects.create(kind='pc', state='stock',
                description='Teste de conversão', specifications=original, asset_tag='TEST-MIGRATION')
            executor = MigrationExecutor(connection)
            executor.migrate([('panel', '0015_equipment_components')])
            new_apps = executor.loader.project_state([('panel', '0015_equipment_components')]).apps
            current = new_apps.get_model('panel', 'Equipment').objects.get(pk=old.pk)
            self.assertEqual(current.specifications, original)
            self.assertEqual(current.asset_tag, 'TEST-MIGRATION')
            self.assertEqual(current.components[0]['model'], 'i7-7700')
            self.assertEqual(current.components[0]['family'], 'Intel Core i7')
            self.assertEqual(current.components[1], dict(type='ram', family='DDR4', model='', capacity='8 GB', quantity=2))
            self.assertEqual(current.components[2]['capacity'], '240 GB')
            self.assertEqual(current.components[3]['model'], 'Fonte especial 500W')
        finally:
            MigrationExecutor(connection).migrate(latest)
