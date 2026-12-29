"""Build the architecture-independent Debian package, including its directory tree."""
import io
import tarfile
import time
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / 'agents/linux'
VERSION = '1.0.6'


def tar(entries):
    """Write directories before files: dpkg does not create omitted parents."""
    buf = io.BytesIO()
    timestamp = int(time.time())
    with tarfile.open(fileobj=buf, mode='w:gz', format=tarfile.GNU_FORMAT) as archive:
        directories = set()

        def info(name, mode):
            item = tarfile.TarInfo('./' + name if name != '.' else '.')
            item.mode = mode
            item.uid = item.gid = 0
            item.uname = item.gname = 'root'
            item.mtime = timestamp
            return item

        def directory(name):
            if name not in directories:
                item = info(name, 0o755)
                item.type = tarfile.DIRTYPE
                archive.addfile(item)
                directories.add(name)

        directory('.')
        for name, data, mode in entries:
            # Include every parent explicitly, even on a fresh Linux installation.
            for parent in reversed(PurePosixPath(name).parents):
                directory(str(parent))
            item = info(name, mode)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    return buf.getvalue()


def source(name):
    return (FOLDER / name).read_text(encoding='utf-8-sig').encode('utf-8')


def build():
    inventory_agent = (ROOT / 'scripts/inventory_agent.py').read_text(encoding='utf-8-sig').encode('utf-8')
    control = (f'Package: nexoit-agent\nVersion: {VERSION}\nArchitecture: all\n'
               'Maintainer: NexoIT\nDepends: python3, systemd, adduser, ca-certificates, python3-tk, pkexec | policykit-1\n'
               'Description: NexoIT read-only inventory agent\n').encode()
    members = [
        ('debian-binary', b'2.0\n'),
        ('control.tar.gz', tar([('control', control, 0o644)] +
                              [(n, source(n), 0o755) for n in ('postinst', 'prerm', 'postrm')])),
        ('data.tar.gz', tar([
            ('usr/lib/nexoit-agent/inventory_agent.py', inventory_agent, 0o644),
            ('usr/sbin/nexoit-agent-configure', source('configure.py'), 0o755),
            ('usr/bin/nexoit-agent-gui', source('configure_gui.py'), 0o755),
            ('usr/lib/nexoit-agent/launch_desktop.py', source('launch_desktop.py'), 0o755),
            ('usr/share/applications/nexoit-agent.desktop', source('nexoit-agent.desktop'), 0o644),
            ('usr/share/polkit-1/actions/com.nexoit.agent.policy', source('com.nexoit.agent.policy'), 0o644),
            ('usr/share/icons/hicolor/scalable/apps/nexoit-agent.svg', (ROOT / 'static/favicon.svg').read_bytes(), 0o644),
            ('lib/systemd/system/nexoit-agent.service', source('nexoit-agent.service'), 0o644),
            ('lib/systemd/system/nexoit-agent.timer', source('nexoit-agent.timer'), 0o644),
        ])),
    ]
    out = FOLDER / f'nexoit-agent_{VERSION}_all.deb'
    with out.open('wb') as file:
        file.write(b'!<arch>\n')
        for name, data in members:
            header = f'{name+"/":<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n'.encode()
            assert len(header) == 60
            file.write(header)
            file.write(data)
            if len(data) % 2:
                file.write(b'\n')
    return out


if __name__ == '__main__':
    package = build()
    print(package, package.stat().st_size)
