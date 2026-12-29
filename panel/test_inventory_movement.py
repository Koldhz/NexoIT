from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from .models import Equipment, EquipmentMovement, Person


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class InventoryMovementTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('inventory-test')
        self.client.force_login(self.user)
        self.person = Person.objects.create(name='Pessoa de teste')
        self.item = Equipment.objects.create(person=self.person, state='assigned', kind='cpu', description='CPU de teste', quantity=1)

    def test_inventory_editor_returns_equipment_and_stock_exposes_movement(self):
        url = reverse('equipment_move', args=[self.item.pk])
        return_url = reverse('inventory_equipment_return', args=[self.item.pk])
        response = self.client.get(reverse('inventory_equipment_edit', args=[self.item.pk]))
        self.assertContains(response, 'Devolver ao estoque')
        self.assertContains(response, return_url)
        self.assertContains(self.client.get(reverse('stock'), {'state': 'assigned'}), url)
        response = self.client.get(url)
        self.assertEqual(response.context['form'].initial['state'], 'stock')
        self.assertContains(response, '>Pessoa de teste</option>')
        self.assertNotContains(response, 'Person object (')
        self.item.refresh_from_db()
        self.assertEqual(self.item.state, 'assigned')
        self.assertEqual(self.client.get(return_url).status_code, 405)
        response = self.client.post(return_url, {'revision': self.item.updated_at.isoformat()})
        self.assertRedirects(response, reverse('inventory'))
        self.item.refresh_from_db()
        self.assertEqual(self.item.state, 'stock')
        self.assertIsNone(self.item.person_id)
        self.assertEqual(self.item.quantity, 1)
        movement = EquipmentMovement.objects.get(equipment=self.item)
        self.assertEqual(movement.origin, self.person.name)
        self.assertEqual(movement.destination, 'Em estoque')
        self.assertEqual(movement.actor, self.user)

    def test_unauthenticated_movement_is_denied(self):
        self.client.logout()
        response = self.client.post(reverse('equipment_move', args=[self.item.pk]), {'quantity': 1, 'state': 'stock', 'revision': self.item.updated_at.isoformat()})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)
        self.item.refresh_from_db()
        self.assertEqual(self.item.state, 'assigned')
        self.assertFalse(EquipmentMovement.objects.exists())

    def test_external_icon_is_available_and_saved(self):
        from .forms import QuickLinkForm
        from .templatetags.panel_icons import icon
        self.assertIn(('external', 'Externo'), list(QuickLinkForm().fields['icon'].choices))
        form = QuickLinkForm(data={'name': 'Referencia externa', 'url': 'https://example.com/', 'icon': 'external'})
        self.assertTrue(form.is_valid(), form.errors)
        link = form.save()
        link.refresh_from_db()
        self.assertEqual(link.icon, 'external')
        self.assertIn('icon-external', str(icon(link.icon)))
