"""Validate the credentials boundary and desktop-to-privileged-helper protocol."""
import base64
import importlib.util
import io
import json
import subprocess
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[1] / 'agents/linux'


def load(name):
    spec = importlib.util.spec_from_file_location('nexoit_linux_'+name, FOLDER/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_code(url='https://test.example.com', token='A'*43, ca=''):
    return 'NEXO1.'+base64.b64encode(json.dumps({'url':url,'token':token,'ca':ca}).encode()).decode()


class LinuxGuiTests(TestCase):
    def test_provisioning_code_and_invalid_inputs(self):
        helper = load('configure')
        self.assertEqual(helper.parse_code(install_code()), ('https://test.example.com','A'*43,None))
        for value in ('bad', install_code('http://test.example.com'), install_code('https://test.example.com/path'),
                      install_code('https://user@test.example.com'), install_code('https://test.example.com:99999'),
                      install_code(token='oops'), install_code(ca='bad!'), 'NEXO1.'+'A'*100000):
            with self.subTest(value=value[:20]), self.assertRaises((ValueError, OSError)):
                helper.parse_code(value)

    def test_gui_uses_fixed_helper_and_private_stdin(self):
        gui = load('configure_gui')
        code = install_code()
        with patch.object(gui.os.path,'isfile',return_value=True), patch.object(gui.subprocess,'run') as run:
            for result in (0,2,3,4,126,127):
                run.return_value.returncode=result
                self.assertEqual(gui.submit_code(code),result)
            argv = run.call_args.args[0]
            self.assertEqual(argv, ['/usr/bin/pkexec','--disable-internal-agent','/usr/sbin/nexoit-agent-configure','--stdin'])
            self.assertNotIn(code, argv)
            self.assertEqual(run.call_args.kwargs['input'], code)
            self.assertEqual(run.call_args.kwargs['stdout'],subprocess.DEVNULL)
            self.assertEqual(run.call_args.kwargs['stderr'],subprocess.DEVNULL)
            run.side_effect = subprocess.TimeoutExpired(argv,180)
            self.assertEqual(gui.submit_code(code),124)
        with patch.object(gui.os.path,'isfile',return_value=False):
            self.assertEqual(gui.submit_code(code),126)
        self.assertEqual(gui.submit_code('invalid'),2)

    def test_helper_refuses_unprivileged_and_does_not_log_secrets(self):
        helper = load('configure')
        if not hasattr(helper.os,'geteuid'):
            setattr(helper.os,'geteuid',lambda: 1000)
            self.addCleanup(delattr,helper.os,'geteuid')
        with patch.object(helper.os,'geteuid',return_value=1000), patch('sys.stderr',new_callable=io.StringIO), patch.object(helper,'configure') as cfg:
            self.assertEqual(helper.main(),4)
            cfg.assert_not_called()
        code=install_code()
        with patch.object(helper.os,'geteuid',return_value=0), patch('sys.argv',['helper','--stdin']), patch('sys.stdin',io.StringIO(code)), patch('sys.stderr',new_callable=io.StringIO) as err, patch('sys.stdout',new_callable=io.StringIO) as out, patch.object(helper,'configure',return_value=False) as cfg:
            self.assertEqual(helper.main(),3)
            cfg.assert_called_once_with('https://test.example.com','A'*43,None)
            self.assertNotIn(code,err.getvalue()+out.getvalue())
            self.assertNotIn('A'*43,err.getvalue()+out.getvalue())
