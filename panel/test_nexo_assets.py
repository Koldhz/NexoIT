import hashlib
import json
import tempfile
from pathlib import Path
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import InventoryDevice, SoftwareLicense, AssetMaintenance, Equipment, AuditEvent


@override_settings(SECURE_SSL_REDIRECT=False)
class AssetTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin')
        self.tech = get_user_model().objects.create_user('tech')
        self.token = 'A' * 43
        self.device = InventoryDevice.objects.create(name='PC-1', token_hash=hashlib.sha256(self.token.encode()).hexdigest())
        self.report = dict(hostname='PC-1', os='Windows', cpu='CPU', model='Model', architecture='x64', ram_bytes=100, disk_bytes=200)

    def send(self, data=None, token=None, secure=True):
        return self.client.post(reverse('device_report'), json.dumps(self.report if data is None else data), content_type='application/json', secure=secure, HTTP_AUTHORIZATION='Bearer ' + (self.token if token is None else token))

    def test_device_permissions_and_validated_payload(self):
        self.assertEqual(self.send(secure=False).status_code, 400)
        self.assertEqual(self.send(token='B' * 43).status_code, 401)
        self.assertEqual(self.send({**self.report, 'ram_bytes': True}).status_code, 400)
        self.assertEqual(self.send({**self.report, 'username': 'private'}).status_code, 400)
        self.assertEqual(self.send().status_code, 200)
        self.device.refresh_from_db()
        self.assertEqual(self.device.hardware, self.report)
        self.assertEqual(Equipment.objects.count(), 0)
        self.device.active = False
        self.device.save()
        self.assertEqual(self.send().status_code, 401)
        self.assertEqual(self.client.get(reverse('devices')).status_code, 302)
        self.client.force_login(self.tech)
        self.assertContains(self.client.get(reverse('devices')), 'PC-1')

    def test_license_admin_only_and_oversubscription(self):
        self.client.force_login(self.tech)
        data = dict(name='Office', seats=2, allocated=3)
        self.assertEqual(self.client.post(reverse('license_new'), data).status_code, 403)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse('license_new'), data), reverse('licenses'))
        self.assertEqual(SoftwareLicense.objects.get().available, -1)
        self.assertContains(self.client.get(reverse('licenses')), 'Excedido')

    def test_maintenance_completion_idempotent(self):
        equipment = Equipment.objects.create(kind='other', description='Asset', state='stock')
        self.client.force_login(self.tech)
        self.assertRedirects(self.client.post(reverse('maintenance_new'), dict(equipment=equipment.pk, title='Review', due_on=date.today().isoformat())), reverse('maintenance'))
        obj = AssetMaintenance.objects.get()
        url = reverse('maintenance_complete', args=[obj.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse('maintenance'))
        self.assertRedirects(self.client.post(url), reverse('maintenance'))
        obj.refresh_from_db()
        self.assertEqual(obj.completed_by, self.tech)
        self.assertEqual(AuditEvent.objects.filter(action='Manutenção concluída').count(), 1)
        equipment.delete()
        obj.refresh_from_db()
        self.assertIsNone(obj.equipment_id)
        self.assertIn('Asset', obj.equipment_label)

    def test_qr_and_label_require_login(self):
        equipment = Equipment.objects.create(kind='other', description='Asset', state='stock')
        label = reverse('asset_label', args=[equipment.pk])
        qr = reverse('asset_qr', args=[equipment.pk])
        self.assertEqual(self.client.get(label).status_code, 302)
        self.assertEqual(self.client.get(qr).status_code, 302)
        self.client.force_login(self.tech)
        self.assertContains(self.client.get(label), 'Asset')
        from .qr_render import available
        if available():
            response = self.client.get(qr)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'image/png')
            self.assertTrue(response.content.startswith(b'\x89PNG'))
        else:
            self.assertEqual(self.client.get(qr).status_code, 503)

    def test_exchange_dry_run_and_duplicate_rejection(self):
        row = dict(kind='other', description='Asset', quantity=1, asset_tag='A-001', hostname='', serial_number='', operating_system='', computer_type='')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.json'
            source.write_text(json.dumps({'schema': 1, 'assets': [row]}), encoding='utf-8')
            call_command('inventory_exchange', 'import', str(source))
            self.assertEqual(Equipment.objects.count(), 0)
            call_command('inventory_exchange', 'import', str(source), apply=True)
            self.assertEqual(Equipment.objects.count(), 1)
            with self.assertRaises(CommandError):
                call_command('inventory_exchange', 'import', str(source), apply=True)
            output = Path(directory) / 'output.json'
            call_command('inventory_exchange', 'export', str(output))
            self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['assets'], [row])
    def test_agent_token_is_generated_on_registration_and_replaced_only_on_confirmation(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('integrations')), 'Cadastrar agente / gerar token')
        self.assertContains(self.client.get(reverse('agent_new')), 'Gerar token')
        with __import__('unittest.mock',fromlist=['patch']).patch('panel.nexo_integrations.secrets.token_urlsafe',return_value='N'*43):
            response=self.client.post(reverse('agent_new'),{'name':'PC-NOVO'},secure=True)
        self.assertContains(response,'Copiar código de instalação')
        self.assertContains(response,'Copiar token')
        self.assertContains(response,'Copiar endereço')
        self.assertContains(response,'https://testserver')
        self.assertContains(response,'N'*43)
        self.assertIn('no-store',response['Cache-Control'])
        device=InventoryDevice.objects.get(name='PC-NOVO')
        self.assertEqual(device.token_hash,hashlib.sha256(('N'*43).encode()).hexdigest())
        self.assertNotContains(self.client.get(reverse('integrations')),'N'*43)
        self.assertEqual(self.send(token='N'*43).status_code,200)
        self.assertContains(self.client.get(reverse('agent_rotate',args=[device.pk])),'O token anterior deixará de funcionar')
        device.refresh_from_db()
        self.assertEqual(device.token_hash,hashlib.sha256(('N'*43).encode()).hexdigest())
        with __import__('unittest.mock',fromlist=['patch']).patch('panel.nexo_integrations.secrets.token_urlsafe',return_value='R'*43):
            response=self.client.post(reverse('agent_rotate',args=[device.pk]),{},secure=True)
        self.assertContains(response,'R'*43)
        self.assertEqual(self.send(token='N'*43).status_code,401)
        self.assertEqual(self.send(token='R'*43).status_code,200)


    def test_delete_device_is_admin_post_only_revokes_token_and_preserves_manual_assets(self):
        equipment = Equipment.objects.create(kind='other', description='Manual', state='stock')
        self.assertEqual(self.send().status_code, 200)
        url = reverse('device_delete', args=[self.device.pk])
        self.client.force_login(self.tech)
        self.assertNotContains(self.client.get(reverse('devices')), url)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('devices')), url)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse('devices'))
        self.assertFalse(InventoryDevice.objects.filter(pk=self.device.pk).exists())
        self.assertEqual(self.send().status_code, 401)
        self.assertTrue(Equipment.objects.filter(pk=equipment.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action='Dispositivo excluído', detail='PC-1').exists())

    def test_delete_revoked_device_from_integrations(self):
        self.device.active = False
        self.device.save()
        self.client.force_login(self.admin)
        url = reverse('agent_delete', args=[self.device.pk])
        self.assertContains(self.client.get(reverse('integrations')), url)
        self.assertRedirects(self.client.post(url), reverse('integrations'))
        self.assertFalse(InventoryDevice.objects.filter(pk=self.device.pk).exists())
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_installation_code_includes_only_verified_exported_ca(self):
        import base64
        import os
        import ssl
        from unittest.mock import patch
        from .agent_provisioning import installation_code
        with tempfile.TemporaryDirectory() as folder, override_settings(DATA_DIR=Path(folder), LOCAL_TEST_MODE=False), patch.dict(os.environ, {'CADDY_CONFIG':'Caddyfile'}):
            ca_der = b'test-public-ca'
            (Path(folder)/'agent-ca.crt').write_text(ssl.DER_cert_to_PEM_cert(ca_der), encoding='ascii')
            code, fingerprint = installation_code('https://192.0.2.1:9443', 'A'*43)
            payload = json.loads(base64.b64decode(code[6:]))
            self.assertEqual(payload['url'], 'https://192.0.2.1:9443')
            self.assertEqual(payload['token'], 'A'*43)
            self.assertEqual(base64.b64decode(payload['ca']), ca_der)
            self.assertEqual(fingerprint.replace(':',''), hashlib.sha256(ca_der).hexdigest().upper())
            with patch.dict(os.environ, {'CADDY_CONFIG':'Caddyfile.public'}):
                code, fingerprint = installation_code('https://example.test', 'A'*43)
                self.assertEqual(json.loads(base64.b64decode(code[6:]))['ca'], '')
                self.assertEqual(fingerprint, '')

    def test_extended_inventory_and_human_capacity_labels(self):
        expanded={**self.report,'schema_version':2,'agent_version':'1.0.3','manufacturer':'Dell','serial_number':'TEST-SERIAL','os_version':'24H2 Build 26100','cpu_cores':4,'cpu_threads':8,'ram_bytes':16905961472,'disk_bytes':495236149248,'ram_modules':[{'capacity_bytes':16*1024**3,'technology':'DDR4','speed_mhz':3200}],'disks':[{'model':'Sample NVMe','capacity_bytes':512000000000,'technology':'SSD','interface':'NVMe'}],'monitors':[{'model':'Sample Monitor','resolution':'1920x1080'}]}
        self.assertEqual(self.send(expanded).status_code,200)
        self.device.refresh_from_db()
        self.assertEqual(self.device.hardware,expanded)
        self.client.force_login(self.tech)
        page=self.client.get(reverse('devices'))
        self.assertContains(page,'16 GiB')
        self.assertContains(page,'512 GB')
        self.assertNotContains(page,'16905961472')
        detail=self.client.get(reverse('device_detail',args=[self.device.pk]))
        self.assertContains(detail,'Sample NVMe')
        self.assertContains(detail,'Sample Monitor')
        self.assertContains(detail,'24H2 Build 26100')
        self.assertContains(detail,'15,7 GiB')
        self.assertEqual(Equipment.objects.count(),0)
        self.assertEqual(self.send({**expanded,'schema_version':3}).status_code,400)
        self.assertEqual(self.send({**expanded,'disks':[{'model':'bad','capacity_bytes':True}]}).status_code,400)
        self.assertEqual(self.send({**expanded,'monitors':[{'model':'bad','username':'private'}]}).status_code,400)
        self.assertEqual(self.send({**expanded,'gpus':[{'model':'x'}]*25}).status_code,400)
        self.assertEqual(self.send().status_code,200)
        self.assertContains(self.client.get(reverse('devices')), '100 B')

    def test_legacy_capacity_conversion(self):
        from .agent_inventory import capacity
        self.assertEqual(capacity(16905961472,True),'15,7 GiB')
        self.assertEqual(capacity(495236149248),'495,2 GB')
        self.assertEqual(capacity(1000000000000),'1 TB')
        self.assertEqual(capacity(0),'—')
