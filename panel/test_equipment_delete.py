from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import AuditEvent, Equipment, EquipmentMovement, Person


@override_settings(SECURE_SSL_REDIRECT=False)
class EquipmentDeleteTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user('admin', is_superuser=True)
        self.operator = get_user_model().objects.create_user('operator', is_staff=True)
        self.person = Person.objects.create(name='Pessoa de teste')
        self.item = Equipment.objects.create(person=self.person, kind='pc', description='PC de teste')
        self.move = EquipmentMovement.objects.create(equipment=self.item, description=self.item.description,
            quantity=1, origin='Em estoque', destination=self.person.name, actor=self.operator)
        self.url = reverse('equipment_delete', args=[self.item.pk])
        self.data = {'revision': self.item.updated_at.isoformat()}

    def test_direct_access_requires_superuser_and_csrf(self):
        self.assertEqual(self.client.post(self.url, self.data).status_code, 302)
        self.client.force_login(self.operator)
        listing = self.client.get(reverse('stock'), {'state': 'all'})
        self.assertNotContains(listing, self.url)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.url, self.data).status_code, 403)
        self.assertTrue(Equipment.objects.filter(pk=self.item.pk).exists())
        self.assertEqual(EquipmentMovement.objects.count(), 1)

    def test_confirmed_delete_keeps_history_and_blocks_stale_requests(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        listing = client.get(reverse('stock'), {'state': 'all'})
        self.assertContains(listing, self.url)
        self.assertContains(client.get(self.url), 'Confirmar exclusão')
        self.assertTrue(Equipment.objects.filter(pk=self.item.pk).exists())
        token = client.cookies['nexoit_csrf'].value
        person_revision = self.person.updated_at
        self.item.description = 'PC revisado'
        self.item.save()
        self.assertContains(client.post(self.url, self.data, HTTP_X_CSRFTOKEN=token),
            'O equipamento mudou', status_code=409)
        self.assertEqual(EquipmentMovement.objects.count(), 1)
        data = {'revision': self.item.updated_at.isoformat()}
        self.assertRedirects(client.post(self.url, data, HTTP_X_CSRFTOKEN=token), reverse('stock'))
        self.assertFalse(Equipment.objects.filter(pk=self.item.pk).exists())
        self.move.refresh_from_db()
        self.assertIsNone(self.move.equipment_id)
        removal = EquipmentMovement.objects.get(destination='Excluído')
        self.assertEqual(removal.origin, self.person.name)
        self.assertEqual(removal.actor, self.admin)
        self.assertTrue(AuditEvent.objects.filter(action='Equipamento excluído', actor=self.admin).exists())
        self.person.refresh_from_db()
        self.assertGreater(self.person.updated_at, person_revision)
        self.assertEqual(client.post(self.url, data, HTTP_X_CSRFTOKEN=token).status_code, 404)
        self.assertEqual(EquipmentMovement.objects.count(), 2)
