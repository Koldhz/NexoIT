from django.test import SimpleTestCase

from .component_forms import ComponentsField
from .inventory_sharepoint import parse_parts, render_component
from .pc_components import component_family_from_model, cpu_clock_label, cpu_family_from_model, infer_component_family


class CPUFamilyTests(SimpleTestCase):
    def test_clock_uses_exact_model_or_frequency_explicit_in_description(self):
        self.assertEqual(cpu_clock_label('AMD Ryzen 5 8500G'), '3,5 GHz base · até 5 GHz')
        self.assertEqual(cpu_clock_label('Intel(R) Core(TM) i5-8500 CPU @ 3.00GHz'),
                         '3 GHz base · até 4,1 GHz')
        self.assertEqual(cpu_clock_label('Modelo de teste @ 2.8GHz'), '2,8 GHz informado')
        self.assertEqual(cpu_clock_label('Processador sem modelo'), '')

    def test_recognizes_catalog_models_and_full_hardware_descriptions(self):
        examples = {
            'Intel(R) Core(TM) i5-8500 CPU @ 3.00GHz': 'Intel Core i5',
            'i7–12700': 'Intel Core i7',
            'AMD Ryzen 5 5600G with Radeon Graphics': 'AMD Ryzen 5',
            'Intel(R) N100': 'Intel Processor N',
            'Intel Xeon(R) CPU E5-2620 v4': 'Intel Xeon',
            'Intel Core Ultra 5 125H': 'Intel Core Ultra 5',
        }
        for model, family in examples.items():
            with self.subTest(model=model):
                self.assertEqual(cpu_family_from_model(model), family)

    def test_leaves_unknown_conflicting_and_explicit_families_unchanged(self):
        for model in ('Modelo não informado', 'i5-8500 / i7-12700', 'Intel Ryzen 5 5600G', 'Intel Core'):
            self.assertIsNone(cpu_family_from_model(model))
        row = dict(type='cpu', family='AMD Ryzen 7', model='i5-8500', capacity='', quantity=1)
        self.assertEqual(infer_component_family(row), row)

    def test_form_and_import_fill_family_while_export_keeps_original_model(self):
        model = 'Intel(R) Core(TM) i5-8500 CPU @ 3.00GHz'
        row = dict(type='cpu', family='', model=model, capacity='', quantity=1)
        cleaned = ComponentsField().clean([row])
        self.assertEqual(cleaned[0]['family'], 'Intel Core i5')
        self.assertEqual(row['family'], '')
        imported = parse_parts(3, model)[0]
        self.assertEqual(imported, cleaned[0])
        self.assertEqual(render_component(imported), model)


class MemoryAndSSDFamilyTests(SimpleTestCase):
    def test_memory_uses_explicit_ddr_or_pc_codes_only(self):
        for model, family in (
            ('8GBDDR4 3200', 'DDR4'),
            ('16 GB PC5-44800', 'DDR5'),
            ('4GB DDR3L', 'DDR3'),
            ('8 GB LPDDR4X', 'LPDDR4'),
            ('16 GB 3200 MHz', None),
            ('DDR3 / DDR4', None),
            ('GDDR6', None),
        ):
            with self.subTest(model=model):
                self.assertEqual(component_family_from_model('ram', model), family)

    def test_ssd_detection_does_not_guess_interface_or_reclassify_hdd(self):
        for model, family in (
            ('480GBSSD', 'SSD'),
            ('SSD M.2 240 GB', 'SSD'),
            ('SSD SATA III 480 GB', 'SSD SATA'),
            ('512 GB NVMe', 'SSD NVMe'),
            ('SSD SAS 800 GB', 'SSD SAS'),
            ('M.2 256 GB', None),
            ('HD SATA 1 TB', None),
            ('SSD 120 GB + HDD 1 TB', None),
            ('SSD NVMe / SATA', None),
        ):
            with self.subTest(model=model):
                self.assertEqual(component_family_from_model('storage', model), family)

    def test_fill_and_export_keep_original_description_and_capacity(self):
        memory = parse_parts(4, '8GBDDR4')[0]
        disk = parse_parts(5, 'SSD 480 GB')[0]
        self.assertEqual(memory['family'], 'DDR4')
        self.assertEqual(disk['family'], 'SSD')
        self.assertEqual(render_component(memory), '8GBDDR4')
        self.assertEqual(render_component(disk), 'SSD 480 GB')
        self.assertEqual(infer_component_family({**disk, 'model': 'SSD NVMe 480 GB'})['family'], 'SSD NVMe')
        manual = {**memory, 'family': 'DDR5', 'capacity': '8 GB'}
        self.assertEqual(ComponentsField().clean([manual]), [manual])
