from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import AuditEvent, Equipment, EquipmentMovement, Person


@override_settings(SECURE_SSL_REDIRECT=False)
class PersonDeleteTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name='Pessoa de teste')
        self.pc = Equipment.objects.create(person=self.person, kind='pc', description='PC de teste')
        self.movement = EquipmentMovement.objects.create(
            equipment=self.pc, description=self.pc.description, quantity=1,
            origin='Em estoque', destination=self.person.name,
        )
        self.url = reverse('person_delete', args=[self.person.pk])
        self.tech = get_user_model().objects.create_user('tecnico')

    def test_only_authorized_technician_can_remove_person_and_linked_items(self):
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.client.force_login(self.tech)
        self.assertNotContains(self.client.get(reverse('inventory')), self.url)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertTrue(Person.objects.filter(pk=self.person.pk).exists())

        group = Group.objects.create(name='Técnicos do painel')
        group.permissions.add(Permission.objects.get(
            content_type__app_label='panel', content_type__model='person', codename='delete_person'))
        self.tech.groups.add(group)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.tech)
        self.assertNotContains(client.get(reverse('inventory')), self.url)
        self.assertContains(client.get(reverse('person_edit', args=[self.person.pk])), 'Excluir pessoa')
        self.assertEqual(client.get(self.url).status_code, 405)
        self.assertEqual(client.post(self.url).status_code, 403)
        token = client.cookies['nexoit_csrf'].value
        self.assertEqual(client.get(reverse('equipment_delete', args=[self.pc.pk])).status_code, 403)
        stock = Equipment.objects.create(kind='mouse', state='stock', description='Item já movimentado')
        self.assertRedirects(client.post(self.url, HTTP_X_CSRFTOKEN=token), reverse('inventory'))
        self.assertFalse(Person.objects.filter(pk=self.person.pk).exists())
        self.assertFalse(Equipment.objects.filter(pk=self.pc.pk).exists())
        self.assertTrue(Equipment.objects.filter(pk=stock.pk, state='stock').exists())
        self.assertTrue(EquipmentMovement.objects.filter(pk=self.movement.pk, equipment=None).exists())
        self.assertTrue(EquipmentMovement.objects.filter(destination='Excluído', actor=self.tech).exists())
        self.assertTrue(AuditEvent.objects.filter(action='Pessoa e equipamentos vinculados excluídos', actor=self.tech).exists())

    def test_new_technician_can_create_person_and_delete_inventory_items(self):
        admin = get_user_model().objects.create_user('admin', is_superuser=True)
        self.client.force_login(admin)
        data = {'username': 'novo-tecnico', 'password1': 'Senha-de-teste-3947!',
                'password2': 'Senha-de-teste-3947!'}
        self.assertRedirects(self.client.post(reverse('technician_new'), data), reverse('technicians'))
        technician = get_user_model().objects.get(username=data['username'])
        self.assertTrue(technician.has_perm('panel.delete_person'))
        self.assertTrue(technician.has_perm('panel.delete_equipment'))
        self.assertTrue(technician.has_perm('panel.add_person'))
        self.client.force_login(technician)
        self.assertContains(self.client.get(reverse('inventory')), 'Cadastrar pessoa')
        self.assertEqual(self.client.get(reverse('person_new')).status_code, 200)

    def test_card_color_validates_choices_and_can_be_cleared(self):
        url = reverse('person_card_color', args=[self.person.pk])
        self.assertEqual(self.client.post(url, {'card_color': 'red'}).status_code, 302)
        self.client.force_login(self.tech)
        self.assertEqual(self.client.get(url).status_code, 405)
        for value, expected in [('red', 'red'), ('blue', 'red'), ('yellow', 'yellow'), ('', '')]:
            self.assertRedirects(self.client.post(url, {'card_color': value}), reverse('inventory'))
            self.person.refresh_from_db()
            self.assertEqual(self.person.card_color, expected)
            if expected:
                self.assertContains(self.client.get(reverse('inventory')), 'person-card--' + expected)

    def test_inventory_item_edit_and_delete_preserve_its_owner(self):
        edit = reverse('inventory_equipment_edit', args=[self.pc.pk])
        delete = reverse('inventory_equipment_delete', args=[self.pc.pk])
        self.client.force_login(self.tech)
        self.assertEqual(self.client.get(delete).status_code, 403)
        self.assertEqual(self.client.get(reverse('person_new')).status_code, 403)
        page = self.client.get(reverse('person_edit', args=[self.person.pk]), {'popup': '1'})
        self.assertContains(page, edit)
        self.assertRedirects(self.client.post(edit, {
            'description': 'Modelo revisado', 'quantity': 1, 'components_present': '1',
            'revision': self.pc.updated_at.isoformat(),
        }), reverse('inventory'))
        self.pc.refresh_from_db()
        self.assertEqual(self.pc.description, 'Modelo revisado')
        self.tech.user_permissions.add(Permission.objects.get(
            content_type__app_label='panel', content_type__model='equipment', codename='delete_equipment'))
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.tech)
        self.assertContains(client.get(delete), 'Confirmar exclusão')
        self.assertEqual(client.post(delete).status_code, 403)
        token = client.cookies['nexoit_csrf'].value
        self.assertRedirects(client.post(delete, {'revision': self.pc.updated_at.isoformat()},
                                         HTTP_X_CSRFTOKEN=token), reverse('inventory'))
        self.assertTrue(Person.objects.filter(pk=self.person.pk).exists())
        self.assertFalse(Equipment.objects.filter(pk=self.pc.pk).exists())
