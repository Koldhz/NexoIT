"""The installer must only launch a GUI in a real local non-root session."""
import importlib.util
import stat
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[1]/'agents/linux'
SPEC = importlib.util.spec_from_file_location('launch_desktop', FOLDER/'launch_desktop.py')
launcher=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


def session(uid=1000, mode='x11', active='yes', remote='no', seat='seat0', cls='user', display=':0'):
    return f'Active={active}\nRemote={remote}\nType={mode}\nClass={cls}\nSeat={seat}\nUser={uid}\nDisplay={display}\n'


class DesktopLaunchTests(TestCase):
    def test_only_local_active_graphical_seat(self):
        with patch.object(launcher,'execute',side_effect=['1 1000 mint seat0\n2 1001 other\n3 0 root\n',session(),session(uid=1001,remote='yes'),session(uid=0)]):
            self.assertEqual(launcher.active_desktop(),(1000,':0'))
        with patch.object(launcher,'execute',side_effect=['1 999 mint seat0',session(uid=999)]):
            self.assertEqual(launcher.active_desktop(),(999,':0'))
        for invalid in (session(mode='tty'),session(active='no'),session(remote='yes'),session(seat=''),session(cls='greeter'),session(uid=0)):
            with patch.object(launcher,'execute',side_effect=['1 1000 mint',invalid]):
                self.assertIsNone(launcher.active_desktop())
        with patch.object(launcher,'execute',side_effect=['1 1000 mint\n2 1001 other', session(), session(uid=1001)]):
            self.assertIsNone(launcher.active_desktop())

    def test_launch_runs_under_user_bus_and_fixed_program(self):
        fake_pwd=SimpleNamespace(getpwuid=lambda uid: SimpleNamespace(pw_name='mint'))
        fake_stat=SimpleNamespace(st_uid=1000,st_mode=stat.S_IFSOCK)
        with patch.object(launcher.os,'geteuid',return_value=0,create=True), patch.object(launcher.Path,'exists',return_value=False), patch.object(launcher.Path,'stat',return_value=fake_stat), patch.object(launcher,'active_desktop', return_value=(1000,':0')), patch.dict('sys.modules',{'pwd':fake_pwd}), patch.object(launcher,'execute',side_effect=['DISPLAY=:0\n','']) as run:
            self.assertTrue(launcher.launch())
            argv=run.call_args.args[0]
            self.assertEqual(argv[:6], ['/usr/sbin/runuser','-u','mint','--','/usr/bin/env','-i'])
            self.assertEqual(argv[-1],'/usr/bin/nexoit-agent-gui')
            self.assertIn('--no-block',argv)
            self.assertIn('DBUS_SESSION_BUS_ADDRESS=unix:path='+str(Path('/run/user/1000/bus')),argv)

    def test_headless_unprivileged_or_configured_does_not_launch(self):
        with patch.object(launcher.os,'geteuid',return_value=1000,create=True), patch.object(launcher,'execute') as run:
            self.assertFalse(launcher.launch())
            run.assert_not_called()
        with patch.object(launcher.os,'geteuid',return_value=0,create=True), patch.object(launcher.Path,'exists',return_value=True), patch.object(launcher,'execute') as run:
            self.assertFalse(launcher.launch())
            run.assert_not_called()
        with patch.object(launcher.os,'geteuid',return_value=0,create=True), patch.object(launcher.Path,'exists',return_value=False), patch.object(launcher,'active_desktop',return_value=None), patch.object(launcher,'execute') as run:
            self.assertFalse(launcher.launch())
            run.assert_not_called()
