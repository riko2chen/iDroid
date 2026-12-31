# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated Android Vulkan replay of our own test fixture. No panel controls."""
from contextlib import contextmanager
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hl_device as dev


@contextmanager
def target(serial):
    with dev.usb(serial):
        root = dev.shell('mktemp -d /data/local/tmp/idroid-ca.XXXXXXXX')
        if not re.fullmatch(r'/data/local/tmp/idroid-ca\.[a-zA-Z0-9]{8}', root):
            raise RuntimeError('unexpected device scratch directory')
        uploaded = {}

        def push(local):
            local = local.resolve()
            if local not in uploaded:
                dest = f'{root}/{len(uploaded)}'
                dev.run('adb', 'push', str(local), dest)
                if dev.shell('sha256sum ' + dest).split()[0] != dev.sha(local):
                    raise ValueError('USB transfer mismatch')
                uploaded[local] = dest
            return uploaded[local]

        def run(build, recording, seed):
            exe = push(build / 'compare')
            shader = push(build / 'tile.spv')
            data = push(recording)
            status = dev.shell('dumpsys thermalservice | grep "Thermal Status:"')
            level = int(status.split(':')[-1])
            if level >= 3:
                raise RuntimeError('severe thermal throttling')
            command = (f'chmod 700 {exe} && IDROID_CA_TIMING=1 '
                       f'{exe} {shader} {int(seed)} {data}')
            return dev.shell(command).splitlines(), level

        try:
            yield run
        finally:
            dev.shell('rm -rf ' + root)
