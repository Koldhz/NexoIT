"""Cross-platform collector logic; Linux filesystem is simulated on Windows."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, mock_open


class AgentTests(TestCase):
    def test_linux_collection_with_procfs_and_sysconf(self):
        path = Path(__file__).resolve().parents[1] / 'scripts' / 'inventory_agent.py'
        spec = importlib.util.spec_from_file_location('nexo_inventory_agent', path)
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        def files(name, *args, **kwargs):
            return mock_open(read_data='TestModel' if name.endswith('product_name') else 'model name: Sample CPU\n')()
        with patch.object(agent.platform, 'system', return_value='Linux'), patch.object(agent.platform, 'node', return_value='linux-test'), \
                patch.object(agent.platform, 'platform', return_value='Linux test'), patch.object(agent.platform, 'processor', return_value=''), \
                patch.object(agent.shutil, 'disk_usage', return_value=SimpleNamespace(total=1024)), \
                patch.object(agent.os, 'sysconf', side_effect=lambda field: {'SC_PAGE_SIZE': 4096, 'SC_PHYS_PAGES': 512}[field], create=True), \
                patch('builtins.open', side_effect=files):
            result = agent.collect()
        self.assertEqual(result['hostname'], 'linux-test')
        self.assertEqual(result['ram_bytes'], 4096*512)
        self.assertEqual(result['disk_bytes'], 1024)
        self.assertEqual(result['model'], 'TestModel')
        self.assertEqual(result['cpu'], 'Sample CPU')

    def test_delivery_requires_acknowledgement_and_reports_http_error_without_token(self):
        import io
        import contextlib
        import json
        import tempfile
        from urllib.error import HTTPError
        from unittest.mock import MagicMock
        path = Path(__file__).resolve().parents[1] / 'scripts' / 'inventory_agent.py'
        spec = importlib.util.spec_from_file_location('nexo_inventory_agent', path)
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        token = 'A' * 43
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / 'config.json'
            cfg.write_text(json.dumps({'url': 'https://example.invalid', 'token': token}))
            opener = MagicMock()
            response = opener.open.return_value.__enter__.return_value
            response.status = 200
            with patch.object(agent, 'collect', return_value={'hostname': 'test'}), patch.object(agent, 'build_opener', return_value=opener), patch.object(agent.sys, 'argv', ['agent', '--config', str(cfg)]), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
                response.read.return_value = b'{"ok":true}'
                self.assertEqual(agent.main(), 0)
                response.read.return_value = b'{"unexpected":true}'
                self.assertEqual(agent.main(), 1)
                opener.open.side_effect = HTTPError('https://example.invalid', 401, 'Unauthorized', {}, None)
                self.assertEqual(agent.main(), 1)
                self.assertIn('HTTP 401', errors.getvalue())
                self.assertNotIn(token, errors.getvalue())
