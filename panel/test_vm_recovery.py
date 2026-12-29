from django.test import SimpleTestCase
from scripts.recover_vm_env import extract_env, dotenv


class RecoveryConfigTests(SimpleTestCase):
    def fixture(self):
        image = {'Config': {'Env': ['PATH=/usr/bin', 'PYTHON_VERSION=3.13']}}
        config = {'Config': {'Env': image['Config']['Env'] + [
            'SECRET_KEY=' + 'x'*96, 'PANEL_HOST=192.0.2.10', 'PANEL_PORT=9443',
            'BIND_IP=192.0.2.10', 'ALLOWED_HOSTS=localhost,192.0.2.10',
            'CSRF_TRUSTED_ORIGINS=https://192.0.2.10:9443', 'DEBUG=false',
            'OSTICKET_DB_PASSWORD=demo$pass#value', 'DATA_DIR=/app/data',
        ]}}
        return config, image

    def test_recovery_preserves_original_secret_and_options(self):
        values = extract_env(*self.fixture())
        self.assertEqual(values['SECRET_KEY'], 'x'*96)
        self.assertEqual(values['OSTICKET_DB_PASSWORD'], 'demo$pass#value')
        self.assertNotIn('PATH', values)
        self.assertNotIn('DATA_DIR', values)
        encoded = ''.join(dotenv(values))
        self.assertIn('BIND_IP=192.0.2.10\n', encoded)
        self.assertIn("OSTICKET_DB_PASSWORD='demo$pass#value'\n", encoded)

    def test_refuses_missing_original_key(self):
        config, image = self.fixture()
        config['Config']['Env'] = [item for item in config['Config']['Env'] if not item.startswith('SECRET_KEY=')]
        with self.assertRaises(ValueError):
            extract_env(config, image)

    def test_refuses_complex_values_rather_than_corrupting_them(self):
        with self.assertRaises(ValueError):
            list(dotenv({'TOKEN': 'line\nbreak'}))
