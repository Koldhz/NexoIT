#!/usr/bin/python3
"""Best-effort desktop launch after dpkg, never as root or in an SSH session."""
import os
import re
import stat
import subprocess
from pathlib import Path

LOGINCTL = '/usr/bin/loginctl'
RUNUSER = '/usr/sbin/runuser'
SYSTEMCTL = '/usr/bin/systemctl'
SYSTEMD_RUN = '/usr/bin/systemd-run'


def execute(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=4, check=True).stdout


def active_desktop():
    """Only a single active local graphical user seat is eligible."""
    candidates = {}
    for line in execute([LOGINCTL, 'list-sessions', '--no-legend', '--no-pager']).splitlines():
        identifier = line.split()[0] if line.split() else ''
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', identifier):
            continue
        result = execute([LOGINCTL, 'show-session', identifier, '-p', 'Active', '-p', 'Remote', '-p', 'Type', '-p', 'Class', '-p', 'Seat', '-p', 'User', '-p', 'Display'])
        session = dict(row.split('=',1) for row in result.splitlines() if '=' in row)
        if (session.get('Active') != 'yes' or session.get('Remote') != 'no'
                or session.get('Type') not in ('x11', 'wayland') or session.get('Class') != 'user'
                or not session.get('Seat') or not re.fullmatch(r'[0-9]+', session.get('User',''))):
            continue
        uid = int(session['User'])
        if uid == 0:  # Live Mint sessions may use UID 999.
            continue
        candidates[uid] = session.get('Display','')
    return next(iter(candidates.items())) if len(candidates) == 1 else None


def launch():
    """Ask the user's systemd manager to open the GUI, without blocking dpkg."""
    if os.geteuid() != 0 or Path('/etc/nexoit-agent/config.json').exists():
        return False
    target = active_desktop()
    if target is None:
        return False
    uid, display = target
    import pwd  # POSIX-only; imported here so session selection is testable on Windows.
    account = pwd.getpwuid(uid)
    runtime = Path('/run/user') / str(uid)
    bus = runtime / 'bus'
    # Use only the selected logged-in user's own runtime and session bus.
    if runtime.stat().st_uid != uid or bus.stat().st_uid != uid or not stat.S_ISSOCK(bus.stat().st_mode):
        return False
    prefix = [RUNUSER, '-u', account.pw_name, '--', '/usr/bin/env', '-i',
              'XDG_RUNTIME_DIR='+str(runtime), 'DBUS_SESSION_BUS_ADDRESS=unix:path='+str(bus)]
    environment = execute(prefix + [SYSTEMCTL, '--user', 'show-environment'])
    args = prefix + [SYSTEMD_RUN, '--user', '--no-block', '--collect', '--unit=nexoit-agent-setup']
    # Tk relies on X11/XWayland. Use the session user's existing display, or a
    # strictly validated local display from logind. Never read Xauthority as root.
    if not any(line.startswith('DISPLAY=') and line[8:] for line in environment.splitlines()):
        if not re.fullmatch(r':[0-9]+(?:\.[0-9]+)?', display):
            return False
        args.append('--setenv=DISPLAY='+display)
    execute(args + ['/usr/bin/nexoit-agent-gui'])
    return True


if __name__ == '__main__':
    try:
        if launch():
            print('Configurador solicitado na sessão gráfica ativa.')
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        # Installation succeeds even on headless systems or desktops without
        # a usable user bus. The menu shortcut and CLI are always available.
        print('Abertura automática indisponível; use o menu NexoIT.')
