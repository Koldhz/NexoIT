from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Equipment, EquipmentMovement, Person


@override_settings(SECURE_SSL_REDIRECT=False)
class ComputerRegistrationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('tecnico-computadores')
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label='panel', codename='add_person'))
        self.client.force_login(self.user)

    def test_dashboard_counts_desktops_notebooks_and_nested_pieces(self):
        from unittest.mock import patch

        from .views import equipment_category_chart
        Equipment.objects.create(kind='pc', state='stock', computer_type='desktop', description='Desktop')
        Equipment.objects.create(kind='pc', state='stock', computer_type='notebook', description='Notebook',
            components=[dict(type='monitor', family='', model='Monitor teste', capacity='', quantity=2,
                             resolution='1920x1080'),
                        dict(type='storage', family='Outro', model='Disco', capacity='Não discriminada', quantity=1)])
        Equipment.objects.create(kind='pc', state='stock', description='Computador antigo')
        Equipment.objects.create(kind='monitor', state='stock', description='Avulso', quantity=1)
        Equipment.objects.create(kind='monitor', state='retired', description='Monitor arquivado', quantity=4)
        legacy_kinds = [entry for entry in Equipment.KINDS if entry[0] != 'storage']
        with patch.object(Equipment, 'KINDS', legacy_kinds):
            counts = {bar['label']: bar['total'] for bar in equipment_category_chart()}
        self.assertEqual(counts, {'Desktop': 1, 'Notebook': 1, 'Tipo a definir': 1, 'Monitor': 3, 'Armazenamento': 1})

    def test_monitor_resolution_in_popup_and_colored_read_only_card(self):
        person = Person.objects.create(name='Pessoa teste', card_color='yellow')
        item = Equipment.objects.create(person=person, kind='pc', description='Computador teste')
        url = reverse('inventory_equipment_edit', args=[item.pk])
        popup = self.client.get(url, {'popup': '1'})
        self.assertContains(popup, 'data-editor-content')
        self.assertContains(popup, 'name="components_resolution"')
        self.assertNotContains(popup, '<html')
        data = {'description': item.description, 'revision': item.updated_at.isoformat(),
                'components_present': '1', 'components_type': ['monitor'], 'components_family': [''],
                'components_model': ['Monitor teste'], 'components_capacity': [''],
                'components_quantity': ['1'], 'components_resolution': ['1920x1080']}
        back = reverse('person_edit', args=[person.pk]) + '?popup=1'
        self.assertRedirects(self.client.post(url + '?popup=1', data), back)
        self.assertContains(self.client.get(back), 'Ramal')
        item.refresh_from_db()
        self.assertEqual(item.components[0]['resolution'], '1920x1080')
        page = self.client.get(reverse('inventory'))
        self.assertContains(page, 'person-dialog--yellow')
        self.assertContains(page, 'Full HD')
        self.assertNotContains(page, 'name="card_color"')
        self.assertNotContains(page, url)

    def test_technician_creates_one_computer_with_individual_parts(self):
        response = self.client.post(reverse('person_new'), {'name': 'Pessoa teste', 'add_computer': '1'})
        person = Person.objects.get()
        url = reverse('inventory_equipment_new', args=[person.pk])
        self.assertRedirects(response, url)
        page = self.client.get(url)
        self.assertContains(page, 'Notebook')
        self.assertNotContains(page, 'name="unit_cost"')
        self.assertNotContains(page, 'name="serial_number"')
        data = {'description': 'Notebook teste', 'components_present': '1'}
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertFalse(Equipment.objects.exists())
        self.assertRedirects(self.client.post(url, {
            **data, 'computer_type': 'notebook', 'kind': 'mouse',
            'components_type': ['cpu', 'ram'], 'components_family': ['Intel Core i5', 'DDR4'],
            'components_model': ['i5-8400', ''],
            'components_capacity': ['', '8 GB'], 'components_quantity': ['1', '2'],
        }), reverse('inventory'))
        item = Equipment.objects.get()
        self.assertEqual((item.kind, item.computer_type, item.person_id), ('pc', 'notebook', person.pk))
        self.assertEqual([part['type'] for part in item.components], ['cpu', 'ram'])

    def test_return_requires_confirmation_post_and_preserves_existing_record(self):
        person = Person.objects.create(name='Pessoa teste')
        item = Equipment.objects.create(person=person, kind='pc', description='Computador existente',
                                        asset_tag='PAT-123', serial_number='SER-456')
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        inventory = client.get(reverse('inventory'))
        self.assertContains(inventory, 'PAT-123 · SER-456')
        url = reverse('inventory_equipment_return', args=[item.pk])
        self.assertNotContains(inventory, url)
        self.assertContains(client.get(reverse('inventory_equipment_edit', args=[item.pk]), {'popup': '1'}), url)
        non_matching = {'revision': 'antiga'}
        token = client.cookies['nexoit_csrf'].value
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url, non_matching).status_code, 403)
        self.assertRedirects(client.post(url, non_matching, HTTP_X_CSRFTOKEN=token), reverse('inventory'))
        item.refresh_from_db()
        self.assertEqual(item.state, 'assigned')
        self.assertRedirects(client.post(url, {'revision': item.updated_at.isoformat()},
                                         HTTP_X_CSRFTOKEN=token), reverse('inventory'))
        item.refresh_from_db()
        self.assertEqual((item.state, item.person_id, item.computer_type), ('stock', None, ''))
        self.assertEqual((item.asset_tag, item.serial_number), ('PAT-123', 'SER-456'))
        self.assertTrue(EquipmentMovement.objects.filter(equipment=item, destination='Em estoque', actor=self.user).exists())
