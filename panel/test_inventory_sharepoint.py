from unittest.mock import patch
from django.test import TestCase
from panel.models import Equipment, Person, InventorySheetBinding, InventorySheetState
from panel.inventory_sharepoint import import_inventory, export_inventory, link_inventory_row, SheetError


def row(num, name='Teste', host='PC-DEMO', model='Modelo Demo', cpu='Intel Core i5', ram='16GBDDR4', disk='SSD 240 GB', monitors='Monitor A | Monitor B', tag='00123', os='Windows 11'):
    return {'row': num, 'values': [name, host, model, cpu, ram, disk, monitors, tag, os]}


class InventorySheetTests(TestCase):
    def test_preview_and_import_preserve_source(self):
        source = {'rows': [row(5)]}
        self.assertEqual(import_inventory(source)[0]['status'], 'importado')
        self.assertFalse(Person.objects.exists())
        self.assertFalse(InventorySheetState.objects.exists())
        import_inventory(source, apply=True)
        item = Equipment.objects.get()
        self.assertEqual(item.hostname, 'PC-DEMO')
        self.assertEqual(item.operating_system, 'Windows 11')
        self.assertEqual(item.asset_tag, '00123')
        self.assertEqual([p['model'] for p in item.components if p['type'] == 'monitor'], ['Monitor A', 'Monitor B'])
        self.assertEqual(InventorySheetBinding.objects.get().source, source['rows'][0]['values'])
        with self.assertRaises(SheetError):
            import_inventory(source, apply=True)

    def test_existing_data_wins_and_missing_fields_fill(self):
        p = Person.objects.create(name='Teste')
        item = Equipment.objects.create(person=p, kind='pc', state='assigned', description='Modelo painel',
            components=[dict(type='cpu', family='Outro', model='CPU painel', capacity='', quantity=1)])
        report = import_inventory({'rows': [row(5)]}, apply=True)
        item.refresh_from_db()
        self.assertEqual(item.description, 'Modelo painel')
        self.assertEqual(item.hostname, 'PC-DEMO')
        self.assertEqual(item.components[0]['model'], 'CPU painel')
        self.assertIn('processador', report[0]['fields'])
        with patch('panel.inventory_sharepoint.flow') as flow:
            export_inventory()
            flow.assert_not_called()
        item.operating_system = 'Linux'
        item.save()
        with patch('panel.inventory_sharepoint.flow', return_value={'results': [{'id': item.pk, 'status': 'ok'}]}) as flow:
            export_inventory()
            changes = flow.call_args.args[1]
            self.assertEqual(changes[0]['target'][8], 'Linux')
            self.assertEqual(changes[0]['target'][3], 'Intel Core i5')
            self.assertEqual(changes[0]['target'][2], 'Modelo Demo')
        self.assertEqual(InventorySheetBinding.objects.get().source[8], 'Linux')

    def test_ambiguous_and_duplicate_rows_are_not_imported(self):
        p = Person.objects.create(name='Teste')
        eq = Equipment.objects.create(person=p, kind='pc', description='Existente', state='assigned')
        result = {'rows': [row(5, name='Teste Completo'), row(6, name='A', host='A / B'), row(7, name='B', host='B', tag='same'), row(8, name='C', host='C', tag='same')]}
        report = import_inventory(result, apply=True)
        self.assertTrue(all(r['status'] == 'revisar' for r in report))
        self.assertEqual(Equipment.objects.count(), 1)
        self.assertTrue(InventorySheetBinding.objects.get(equipment=eq).blocked)

    def test_new_pc_and_conflict_retry(self):
        import_inventory({'rows': [row(5)]}, apply=True)
        person = Person.objects.create(name='Novo')
        eq = Equipment.objects.create(person=person, kind='pc', state='assigned', hostname='NOVO-PC', description='PC Novo')
        with patch('panel.inventory_sharepoint.flow', return_value={'results': [{'id': eq.pk, 'status': 'conflict'}]}) as flow:
            export_inventory()
            self.assertEqual(flow.call_args.args[1][0]['expected'], [])
            self.assertFalse(InventorySheetBinding.objects.filter(equipment=eq).exists())
        with patch('panel.inventory_sharepoint.flow', return_value={'results': [{'id': eq.pk, 'status': 'ok'}]}):
            export_inventory()
        self.assertTrue(InventorySheetBinding.objects.filter(equipment=eq).exists())

    def test_no_export_before_initial_import(self):
        with patch('panel.inventory_sharepoint.flow') as flow:
            export_inventory()
            flow.assert_not_called()

    def test_explicit_link_reconciles_blocked_pc_without_writing_sheet(self):
        p = Person.objects.create(name='Teste')
        eq = Equipment.objects.create(person=p, kind='pc', description='PC', state='assigned')
        source = {'rows': [row(5, name='Teste Completo')]}
        import_inventory(source, apply=True)
        self.assertTrue(InventorySheetBinding.objects.get(equipment=eq).blocked)
        link_inventory_row(source, eq.pk, 5)
        self.assertTrue(InventorySheetBinding.objects.get(equipment=eq).blocked)
        link_inventory_row(source, eq.pk, 5, apply=True)
        self.assertFalse(InventorySheetBinding.objects.get(equipment=eq).blocked)
        with patch('panel.inventory_sharepoint.flow') as flow:
            export_inventory()
            flow.assert_not_called()

    def test_confirmed_panel_override_exports_divergence(self):
        person = Person.objects.create(name='Teste')
        pc = Equipment.objects.create(person=person, kind='pc', description='Modelo do painel',
                                      hostname='PC-PAINEL', state='assigned')
        source = {'rows': [row(5)]}
        import_inventory(source, apply=True)
        link_inventory_row(source, pc.pk, 5, apply=True, prefer_panel=True)
        with patch('panel.inventory_sharepoint.flow', return_value={'results': [{'id': pc.pk, 'status': 'ok'}]}) as flow:
            export_inventory()
        self.assertEqual(flow.call_args.args[1][0]['target'][2], 'Modelo do painel')

    def test_selected_incomplete_row_can_be_second_pc(self):
        person = Person.objects.create(name='Teste')
        Equipment.objects.create(person=person, kind='pc', hostname='PC-PRIMEIRO',
                                 description='Primeiro', state='assigned')
        InventorySheetState.objects.create(initialized=True)
        source = {'rows': [row(6, host='', model='', cpu='', ram='', disk='', monitors='', tag='', os='')]}
        link_inventory_row(source, None, 6, person_id=person.pk)
        self.assertEqual(person.equipment.count(), 1)
        report = link_inventory_row(source, None, 6, person_id=person.pk, apply=True)
        self.assertEqual(person.equipment.count(), 2)
        self.assertEqual(Equipment.objects.get(pk=report['equipment']).hostname, '')
        with self.assertRaises(SheetError):
            link_inventory_row(source, None, 6, person_id=person.pk, apply=True)
