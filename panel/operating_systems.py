import re


SYSTEMS = {
    'Windows 7': r'\b(?:windows|win)\s*7\b',
    'Windows 10': r'\b(?:windows|win)\s*10\b',
    'Windows 11': r'\b(?:windows|win)\s*11\b',
    'Debian': r'\bdebian\b',
    'Ubuntu': r'\bubuntu\b',
    'Linux Mint': r'\bmint\b',
    'Linux': r'\blinux\b',
}
FILTERS = {**SYSTEMS, 'Linux': '|'.join(SYSTEMS[name] for name in ('Debian', 'Ubuntu', 'Linux Mint', 'Linux'))}


def system_label(value):
    return next((name for name, pattern in SYSTEMS.items() if re.search(pattern, value, re.I)), value)


def system_icon(value):
    label = system_label(value)
    return {
        'Windows 7': 'windows7', 'Windows 10': 'windows10', 'Windows 11': 'windows11',
        'Debian': 'debian', 'Ubuntu': 'ubuntu', 'Linux Mint': 'mint', 'Linux': 'linux',
    }.get(label, 'monitor')
