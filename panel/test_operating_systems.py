from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .forms import InventoryEquipmentForm
from .models import Equipment, Person


@override_settings(SECURE_SSL_REDIRECT=False)
class OperatingSystemTests(TestCase):
    def test_filters_and_renders_systems_of_linked_pcs(self):
        self.client.force_login(get_user_model().objects.create_user('tecnico-os'))
        linux = Person.objects.create(name='Pessoa Linux')
        windows = Person.objects.create(name='Pessoa Windows')
        Equipment.objects.create(person=linux, kind='pc', description='PC Ubuntu', operating_system='Ubuntu 24.04 LTS')
        Equipment.objects.create(person=linux, kind='pc', description='PC Mint', operating_system='Linux Mint')
        Equipment.objects.create(person=windows, kind='pc', description='PC Windows', operating_system='Windows 11 Pro')
        url = reverse('inventory')
        linux_page = self.client.get(url, {'operating_system': 'Linux'})
        self.assertContains(linux_page, 'Pessoa Linux')
        self.assertNotContains(linux_page, 'Pessoa Windows')
        self.assertContains(linux_page, 'icon-ubuntu', count=2)
        self.assertContains(linux_page, 'icon-mint', count=2)
        self.assertContains(self.client.get(url, {'operating_system': 'Ubuntu'}), 'Pessoa Linux')
        self.assertContains(self.client.get(url, {'operating_system': 'Windows 11'}), 'icon-windows', count=2)

    def test_select_accepts_catalog_and_keeps_the_stored_legacy_value(self):
        item = Equipment.objects.create(kind='pc', state='stock', description='PC', operating_system='Windows 10 Pro')
        data = {'description': 'PC', 'quantity': '1', 'components_present': '1'}
        for value in ('Windows 10 Pro', 'Windows 7', 'Linux', 'Debian', 'Ubuntu', 'Linux Mint', ''):
            form = InventoryEquipmentForm({**data, 'operating_system': value}, instance=item)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data['operating_system'], value)
        self.assertFalse(InventoryEquipmentForm({**data, 'operating_system': 'Valor fora do catálogo'}, instance=item).is_valid())
