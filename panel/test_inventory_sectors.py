from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .forms import InventoryEquipmentForm, PersonForm
from .models import InventorySector, Person


@override_settings(SECURE_SSL_REDIRECT=False)
class InventorySectorTests(TestCase):
    def test_admin_manages_sectors_and_cannot_delete_linked_sector(self):
        user = get_user_model().objects.create_user(username='operador')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('inventory_sectors')).status_code, 403)
        user.is_superuser = True
        user.save(update_fields=['is_superuser'])
        self.assertRedirects(self.client.post(reverse('inventory_sector_new'), {'name': 'TI', 'active': 'on'}),
                             reverse('inventory_sectors'))
        sector = InventorySector.objects.get(name='TI')
        person = Person.objects.create(name='Teste', sector=sector)
        delete = reverse('inventory_sector_delete', args=[sector.pk])
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.client.post(delete)
        self.assertTrue(InventorySector.objects.filter(pk=sector.pk).exists())
        self.client.post(reverse('inventory_sector_edit', args=[sector.pk]), {'name': 'Tecnologia'})
        self.assertIn(sector, PersonForm(instance=person).fields['sector'].queryset)
        self.assertNotIn(sector, PersonForm().fields['sector'].queryset)
        person.sector = None
        person.save(update_fields=['sector'])
        self.client.post(delete)
        self.assertFalse(InventorySector.objects.filter(pk=sector.pk).exists())

    def test_inventory_allows_a_pc_without_specifications(self):
        form = InventoryEquipmentForm({'computer_type': 'desktop', 'components_present': '1'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['description'], 'Computador sem modelo informado')
