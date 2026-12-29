"""Regression checks for the Debian archive, including clean installations."""
import io
import tarfile
from xml.etree import ElementTree
from pathlib import Path, PurePosixPath
from unittest import TestCase


class LinuxAgentPackageTests(TestCase):
    def test_package_declares_parent_directories_before_files(self):
        root = Path(__file__).resolve().parents[1]
        raw = (root / 'agents/linux/nexoit-agent_1.0.6_all.deb').read_bytes()
        self.assertEqual(raw[:8], b'!<arch>\n')
        members = {}
        offset = 8
        while offset < len(raw):
            header = raw[offset:offset+60]
            self.assertEqual(header[58:60], b'`\n')
            name = header[:16].decode().strip().rstrip('/')
            size = int(header[48:58])
            members[name] = raw[offset+60:offset+60+size]
            offset += 60 + size + size % 2
        self.assertEqual(offset, len(raw))
        self.assertEqual(list(members), ['debian-binary', 'control.tar.gz', 'data.tar.gz'])
        self.assertEqual(members['debian-binary'], b'2.0\n')
        with tarfile.open(fileobj=io.BytesIO(members['control.tar.gz'])) as archive:
            control = archive.extractfile('./control').read()
            self.assertIn(b'Version: 1.0.6\n', control)
            self.assertIn(b'Depends: python3, systemd, adduser, ca-certificates, python3-tk, pkexec | policykit-1', control)
            for name in ('postinst', 'prerm', 'postrm'):
                self.assertEqual(archive.getmember('./'+name).mode, 0o755)
            postinst = archive.extractfile('./postinst').read()
            self.assertIn(b'/usr/bin/timeout 15s /usr/bin/python3 /usr/lib/nexoit-agent/launch_desktop.py || true', postinst)
        with tarfile.open(fileobj=io.BytesIO(members['data.tar.gz'])) as archive:
            directories = set()
            files = {}
            for item in archive:
                name = PurePosixPath(item.name)
                self.assertFalse(name.is_absolute())
                self.assertNotIn('..', name.parts)
                self.assertEqual((item.uid, item.gid), (0, 0))
                if name != PurePosixPath('.'):
                    self.assertIn(name.parent, directories, f'missing parent for {name}')
                if item.isdir():
                    self.assertEqual(item.mode, 0o755)
                    directories.add(name)
                else:
                    self.assertTrue(item.isfile())
                    files[str(name)] = item.mode
            self.assertEqual(files, {
                'usr/lib/nexoit-agent/inventory_agent.py': 0o644,
                'usr/sbin/nexoit-agent-configure': 0o755,
                'usr/bin/nexoit-agent-gui': 0o755,
                'usr/lib/nexoit-agent/launch_desktop.py': 0o755,
                'usr/share/applications/nexoit-agent.desktop': 0o644,
                'usr/share/polkit-1/actions/com.nexoit.agent.policy': 0o644,
                'usr/share/icons/hicolor/scalable/apps/nexoit-agent.svg': 0o644,
                'lib/systemd/system/nexoit-agent.service': 0o644,
                'lib/systemd/system/nexoit-agent.timer': 0o644,
            })
            inventory_agent = (root / 'scripts/inventory_agent.py').read_text(encoding='utf-8-sig').encode('utf-8')
            self.assertEqual(archive.extractfile('./usr/lib/nexoit-agent/inventory_agent.py').read(), inventory_agent)

            desktop = archive.extractfile('./usr/share/applications/nexoit-agent.desktop').read().decode()
            self.assertIn('Exec=/usr/bin/nexoit-agent-gui\n', desktop)
            self.assertIn('Terminal=false\n', desktop)
            policy = ElementTree.fromstring(archive.extractfile('./usr/share/polkit-1/actions/com.nexoit.agent.policy').read())
            action = policy.find('action')
            self.assertEqual(action.findtext('defaults/allow_active'), 'auth_admin')
            self.assertEqual(action.findtext('defaults/allow_inactive'), 'no')
            self.assertEqual(action.findtext('defaults/allow_any'), 'no')
            annotations = {item.attrib['key']: item.text for item in action.findall('annotate')}
            self.assertEqual(annotations, {'org.freedesktop.policykit.exec.path':'/usr/sbin/nexoit-agent-configure', 'org.freedesktop.policykit.exec.argv1':'--stdin'})
