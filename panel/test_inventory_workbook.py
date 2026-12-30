from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .inventory_workbook import SPREADSHEET
from .models import Equipment, InventorySector, MFAProfile, Person
from .nexo_mfa import VERIFIED


@override_settings(SECURE_SSL_REDIRECT=False)
class InventoryWorkbookTests(TestCase):
    def setUp(self):
        self.tech = get_user_model().objects.create_user('inventory-tech')
        self.url = reverse('inventory_download')

    def test_download_uses_inventory_access_and_get(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.tech)
        self.assertEqual(self.client.post(self.url).status_code, 405)
        self.assertContains(self.client.get(reverse('inventory')), self.url)

    def test_export_respects_mfa_session_verification(self):
        profile = MFAProfile.objects.create(user=self.tech, version='test-mfa-version')
        self.client.force_login(self.tech)
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse('login'))
        self.assertNotIn('Content-Disposition', response)

        self.client.force_login(self.tech)
        session = self.client.session
        session[VERIFIED] = profile.version
        session.save()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])

    def test_download_contains_all_people_and_assigned_equipment_as_typed_cells(self):
        self.client.force_login(self.tech)
        sector = InventorySector.objects.create(name='TI')
        person = Person.objects.create(name='Ágata', sector=sector, extension='0007', notes='=1+1')
        for index in range(31):
            Person.objects.create(name=f'Pessoa {index:02}')
        Equipment.objects.create(person=person, kind='keyboard', description='Teclado', quantity=4, asset_tag='0003')
        Equipment.objects.create(kind='mouse', description='No estoque', state='stock')

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('.xlsx"', response['Content-Disposition'])
        self.assertIn('no-store', response['Cache-Control'])
        ns = {'s': SPREADSHEET}
        with ZipFile(BytesIO(response.content)) as book:
            self.assertIsNone(book.testzip())
            people = ET.fromstring(book.read('xl/worksheets/sheet1.xml'))
            items = ET.fromstring(book.read('xl/worksheets/sheet2.xml'))

        self.assertEqual(len(people.findall('s:sheetData/s:row', ns)), 33)
        self.assertEqual(len(items.findall('s:sheetData/s:row', ns)), 2)
        self.assertEqual(people.find('.//s:c[@r="D33"]/s:is/s:t', ns).text, '0007')
        self.assertEqual(people.find('.//s:c[@r="F33"]/s:is/s:t', ns).text, '=1+1')
        self.assertIsNone(people.find('.//s:f', ns))
        self.assertEqual(items.find('.//s:c[@r="F2"]/s:v', ns).text, '4')
        self.assertEqual(items.find('.//s:c[@r="G2"]/s:is/s:t', ns).text, '0003')
        self.assertEqual(items.find('s:autoFilter', ns).get('ref'), 'A1:M2')

    def test_listed_tab_groups_components_per_person_and_uses_card_colors(self):
        self.client.force_login(self.tech)
        red = Person.objects.create(name='Ana', card_color=Person.CardColor.RED)
        Person.objects.create(name='Beto', card_color=Person.CardColor.YELLOW)
        Person.objects.create(name='Caio')
        Equipment.objects.create(person=red, kind='pc', description='Estação A', hostname='PC-A',
                                 components=[dict(type='ram', family='DDR4', model='', capacity='8 GB', quantity=2),
                                             dict(type='storage', family='SSD NVMe', model='', capacity='512 GB', quantity=1)])
        Equipment.objects.create(person=red, kind='pc', description='Estação B', hostname='PC-B',
                                 components=[dict(type='ram', family='DDR5', model='', capacity='16 GB', quantity=1)],
                                 specifications='Configuração anterior')

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        ns = {'s': SPREADSHEET}
        with ZipFile(BytesIO(response.content)) as book:
            workbook = ET.fromstring(book.read('xl/workbook.xml'))
            listed = ET.fromstring(book.read('xl/worksheets/sheet3.xml'))
            styles = ET.fromstring(book.read('xl/styles.xml'))

        self.assertEqual([sheet.get('name') for sheet in workbook.findall('s:sheets/s:sheet', ns)],
                         ['Colaboradores', 'Equipamentos', 'Listados'])
        header, ana, beto, caio = listed.findall('s:sheetData/s:row', ns)
        names = [cell.find('s:is/s:t', ns).text for cell in header]

        def value(row, column):
            return row[names.index(column)].find('s:is/s:t', ns).text

        self.assertEqual(value(ana, 'Hostname'), 'PC 1 · PC-A\nPC 2 · PC-B')
        self.assertEqual(value(ana, 'Memória RAM'), 'PC 1 · 2 × DDR4 · 8 GB\nPC 2 · 1 × DDR5 · 16 GB')
        self.assertEqual(value(ana, 'Armazenamento'), 'PC 1 · 1 × SSD NVMe · 512 GB')
        self.assertEqual(value(ana, 'Especificações anteriores'), 'PC 2 · Configuração anterior')
        self.assertEqual(value(ana, 'Cor do card'), 'Vermelho')
        self.assertEqual(value(beto, 'Cor do card'), 'Amarelo')
        self.assertEqual(value(caio, 'Cor do card'), Person.CardColor.NONE.label)
        self.assertIsNone(value(beto, 'Computador'))
        for row, fill in ((ana, '3'), (beto, '4'), (caio, '0')):
            self.assertEqual({styles.find('s:cellXfs', ns)[int(cell.get('s'))].get('fillId') for cell in row}, {fill})
        self.assertEqual(listed.find('s:sheetViews/s:sheetView/s:pane', ns).get('topLeftCell'), 'B2')
