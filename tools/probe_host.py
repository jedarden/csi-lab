#!/usr/bin/env python3
"""Inventory USB/CSI prerequisites without opening serial devices or loading modules."""

import argparse
import glob
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


def inventory():
    devices = []
    for path in sorted(Path('/sys/bus/usb/devices').glob('*')):
        try:
            vendor = (path / 'idVendor').read_text().strip()
            product_id = (path / 'idProduct').read_text().strip()
            if vendor != '303a':
                continue
            product_path = path / 'product'
            devices.append({
                'bus_id': path.name,
                'vendor_id': vendor,
                'product_id': product_id,
                'product': product_path.read_text().strip() if product_path.exists() else None,
            })
        except (OSError, UnicodeError):
            continue
    kernel = __import__('os').uname().release
    modules_path = Path('/proc/modules')
    loaded = modules_path.read_text().splitlines() if modules_path.exists() else []
    return {
        'kernel': kernel,
        'espressif_devices': devices,
        'serial_device_count': len(glob.glob('/dev/serial/by-id/*')),
        'tools': {name: shutil.which(name) is not None
                  for name in ('python3', 'esptool', 'usbip', 'usbipd')},
        'pyserial_available': importlib.util.find_spec('serial') is not None,
        'usbip_modules_on_disk': sorted({p.name.split('.')[0] for p in
            Path('/run/current-system/kernel-modules/lib/modules').glob(
                '*/kernel/drivers/usb/usbip/*.ko*')}),
        'usbip_modules_loaded': sorted(line.split()[0] for line in loaded
            if line.split()[0].startswith(('usbip', 'vhci'))),
        'serial_opened': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ssh', metavar='HOST', help='probe a host using noninteractive SSH')
    args = parser.parse_args()
    if args.ssh:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', args.ssh):
            parser.error('HOST must be a hostname or SSH config alias')
        result = subprocess.run(
            ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
             args.ssh, 'python3 -'],
            input=Path(__file__).read_bytes(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=30, check=False,
        )
        if result.returncode:
            print('Remote probe failed; check SSH access and Python availability.', file=sys.stderr)
            return result.returncode
        # Validate remote output before presenting it as an inventory.
        print(json.dumps(json.loads(result.stdout), indent=2))
    else:
        print(json.dumps(inventory(), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
