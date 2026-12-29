"""One-shot inventory agent, intended for Task Scheduler or a systemd timer."""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import ssl
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError


def clean(value, limit=160):
    return ''.join(c for c in str(value or '') if ord(c)>=32)[:limit].strip()


def read_text(path):
    try:
        return clean(Path(path).read_text(encoding='utf-8',errors='replace'))
    except OSError:
        return ''


def linux_details():
    """Only readable kernel/firmware data; no root privileges or user files."""
    dmi=Path('/sys/class/dmi/id')
    value=lambda name: read_text(dmi/name)
    def firmware(name):
        text=value(name)
        return '' if text.casefold() in ('none','unknown','default string','to be filled by o.e.m.','not specified','no asset tag','system serial number','0') else text
    chassis=value('chassis_type')
    report={'schema_version':2,'agent_version':'1.0.6','manufacturer':value('sys_vendor'),'serial_number':firmware('product_serial'),
            'asset_tag':firmware('chassis_asset_tag'),'computer_type':'Notebook' if chassis in ('8','9','10','14','30','31','32') else 'Desktop' if chassis in ('3','4','5','6','7','15','16','35','36') else '',
            'motherboard':clean(value('board_vendor')+' '+value('board_name')),'bios_version':value('bios_version'),
            'os_version':clean(platform.release()),'cpu_threads':os.cpu_count() or 0,
            'ram_modules':[],'disks':[],'gpus':[],'monitors':[]}
    try:
        info=platform.freedesktop_os_release()
        report['os']=clean(info.get('PRETTY_NAME','Linux'))
    except OSError:
        pass
    try:
        cpuinfo=Path('/proc/cpuinfo').read_text(encoding='utf-8')
        pairs=set()
        for block in cpuinfo.split('\n\n'):
            fields=dict(line.split(':',1) for line in block.splitlines() if ':' in line)
            normalized={k.strip():v.strip() for k,v in fields.items()}
            if 'physical id' in normalized and 'core id' in normalized:
                pairs.add((normalized['physical id'],normalized['core id']))
        if pairs: report['cpu_cores']=len(pairs)
    except OSError:
        pass
    try:
        data=subprocess.run(['lsblk','-J','-b','-d','-o','MODEL,SERIAL,SIZE,ROTA,TRAN,TYPE'],check=True,capture_output=True,text=True,timeout=5)
        for row in json.loads(data.stdout).get('blockdevices',[])[:24]:
            if row.get('type')!='disk': continue
            size=int(row.get('size') or 0)
            if not 0<size<=2**60: continue
            rota=row.get('rota')
            report['disks'].append({'model':clean(row.get('model')),'serial_number':clean(row.get('serial')),
                'capacity_bytes':size,'technology':'HDD' if rota in (True,1,'1') else 'SSD' if rota in (False,0,'0') and row.get('tran') in ('sata','nvme','sas') else '',
                'interface':clean(row.get('tran')).upper()})
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        pass
    try:
        data=subprocess.run(['lspci','-mm'],check=True,capture_output=True,text=True,timeout=5)
        import shlex
        for line in data.stdout.splitlines():
            row=shlex.split(line)
            if len(row)>=4 and row[1] in ('VGA compatible controller','3D controller','Display controller'):
                report['gpus'].append({'model':clean(row[2]+' '+row[3])})
            if len(report['gpus'])>=24: break
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    # EDID descriptor strings are optional; the first advertised timing is not
    # necessarily the active mode, so report only an EDID preferred timing.
    for file in list(Path('/sys/class/drm').glob('card*-*/edid'))[:24]:
        try:
            edid=file.read_bytes()[:128]
            if len(edid)!=128 or edid[:8]!=b'\x00\xff\xff\xff\xff\xff\xff\x00' or sum(edid)%256: continue
            name=serial=resolution=''
            vendor=(edid[8]<<8)|edid[9]
            manufacturer=''.join(chr(64+((vendor>>shift)&31)) for shift in (10,5,0))
            for i in (54,72,90,108):
                item=edid[i:i+18]
                if item[:3]==b'\0\0\0':
                    if item[3]==0xfc: name=clean(item[5:18].decode('ascii','replace'))
                    if item[3]==0xff: serial=clean(item[5:18].decode('ascii','replace'))
                elif i==54 and edid[24]&2:
                    width=item[2]+((item[4]&0xf0)<<4); height=item[5]+((item[7]&0xf0)<<4)
                    if width and height: resolution=f'{width}x{height}'
            report['monitors'].append({'manufacturer':manufacturer,'model':name,'serial_number':serial,'resolution':resolution})
        except OSError:
            continue
    return report


def collect():
    root = os.path.abspath(os.sep)
    report = {'hostname': platform.node()[:120], 'os': platform.platform()[:160],
              'cpu': platform.processor()[:160], 'model': '', 'architecture': platform.machine()[:32],
              'ram_bytes': 0, 'disk_bytes': shutil.disk_usage(root).total}
    if platform.system() == 'Windows':
        # Read-only local Windows APIs, without requiring WMI or administrator access.
        import ctypes
        from ctypes import wintypes
        import winreg

        class MemoryStatus(ctypes.Structure):
            _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [(name, ctypes.c_ulonglong) for name in ('total_phys', 'avail_phys', 'total_page', 'avail_page', 'total_virtual', 'avail_virtual', 'extended_virtual')]

        memory = MemoryStatus()
        memory.length = ctypes.sizeof(memory)
        query = ctypes.windll.kernel32.GlobalMemoryStatusEx
        query.argtypes = [ctypes.POINTER(MemoryStatus)]
        query.restype = wintypes.BOOL
        if not query(ctypes.byref(memory)):
            raise OSError('Memory query failed')
        report['ram_bytes'] = memory.total_phys

        def registry(path, value):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                    return str(winreg.QueryValueEx(key, value)[0]).strip()[:160]
            except OSError:
                return ''

        report['model'] = registry(r'HARDWARE\DESCRIPTION\System\BIOS', 'SystemProductName')
        report['cpu'] = registry(r'HARDWARE\DESCRIPTION\System\CentralProcessor\0', 'ProcessorNameString') or report['cpu']
    elif platform.system() == 'Linux':
        report.update(linux_details())
        report['ram_bytes'] = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
        try:
            with open('/sys/class/dmi/id/product_name', encoding='utf-8') as file:
                report['model'] = file.read(160).strip()
        except OSError:
            pass
        if not report['cpu']:
            with open('/proc/cpuinfo', encoding='utf-8') as file:
                for line in file:
                    if line.startswith('model name'):
                        report['cpu'] = line.split(':', 1)[-1].strip()[:160]
                        break
    else:
        raise ValueError('Unsupported operating system')
    for key in ('hostname','os','cpu','model','architecture'):
        report[key]=clean(report[key],120 if key=='hostname' else 32 if key=='architecture' else 160)
    return report


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview', action='store_true', help='Print collected fields without transmitting.')
    parser.add_argument('--config', type=Path, help='Protected JSON configuration file.')
    args = parser.parse_args()
    try:
        data = json.dumps(collect()).encode()
        if args.preview:
            print(data.decode())
            return 0
        config = json.loads(args.config.read_text(encoding='utf-8')) if args.config else {}
        base = config.get('url', os.environ.get('NEXOIT_URL', '')).rstrip('/')
        token = config.get('token', os.environ.get('NEXOIT_DEVICE_TOKEN', ''))
        ca = config.get('ca')
        url = urlsplit(base)
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment or url.path not in ('', '/') or not token:
            raise ValueError('Invalid agent configuration')
        req = Request(base + '/api/inventory/report/', data=data, headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        from urllib.request import HTTPSHandler
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT) if ca else ssl.create_default_context()
        if ca:
            # Restrict this agent to the provisioned private CA, not the system trust store.
            context.load_verify_locations(cafile=ca)
        with build_opener(NoRedirect(), HTTPSHandler(context=context)).open(req, timeout=20) as response:
            if response.status != 200 or json.loads(response.read(1024)) != {'ok': True}:
                raise ValueError('Server rejected report')
        print('Inventory report accepted.')
        return 0
    except HTTPError as exc:
        print(f'HTTP {exc.code}: ' + ('token inválido, revogado ou dispositivo excluído.' if exc.code == 401 else 'verifique o endereço e o painel.'), file=sys.stderr)
        return 1
    except URLError as exc:
        message = 'certificado HTTPS não confiável; confira a CA da instância.' if isinstance(exc.reason, ssl.SSLCertVerificationError) else 'sem conexão com o painel; confira endereço, rede e firewall.'
        print(message, file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError):
        print('Inventory collection or delivery failed; check configuration and connection.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
