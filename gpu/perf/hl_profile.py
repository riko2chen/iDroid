# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit build, in-place deployment and reversible Duo boot profiles."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess

import hl_device as dev

KERNEL, HOST = 'ikernel.args', 'gpu-host.args'
# Compare pass placement under the same dependency trace. Keep Turnip SAFE's
# uncompressed targets and the saved driver preference intact.
TURNIP = {'turnip-gmem': 'TU_DEBUG=gmem,noubwc',
          'turnip-sysmem': 'TU_DEBUG=sysmem,noubwc',
          'turnip-profiled': 'TU_AUTOTUNE_ALGO=profiled_imm'}
PROFILES = ('current', 'baseline', 'clean', 'queue', 'ca', 'ca-trace',
            'xr-shadow', 'xr', 'uv', 'dependencies', 'batch', 'tasks', 'tasks-home', *TURNIP)


def profile(name, saved):
    if name == 'current':
        return saved
    if name not in PROFILES:
        raise ValueError('unknown policy')
    # Never silently combine policies already present in a user profile.
    kernel = saved[KERNEL] or b''
    if saved[HOST] or any(k in kernel for k in
                          (b'--duo-adaptive-queue', b'--log', b'--only', b'IDROID_CA_DEMAND')):
        raise ValueError('expected a clean baseline or use --profile current')
    if name == 'clean':
        return saved
    extra = ['--log', 'frames']
    if name == 'queue':
        extra += ['--duo-adaptive-queue']
    if name.startswith('ca'):
        extra += ['--only', 'SpringBoard', '--guest-env', 'IDROID_CA_DEMAND_POLICY=1']
        if name == 'ca-trace':
            extra += ['--guest-env', 'IDROID_CA_DEMAND_TRACE=1', '--log', 'trap']
    if name in ('tasks', 'tasks-home'):
        extra += ['--only', 'backboardd', '--guest-env', 'IDROID_CA_TASKS=1']
    trace = {'uv': '63:uv=auto', 'dependencies': '1:deps', 'tasks': '1:deps', 'tasks-home': '1:deps',
             'batch': '8:batch'}.get(name, '1')
    if name in TURNIP:
        trace = '1:deps'
    host = ['--env', 'M2V_TRACE_PASSES=' + trace, '--trace-frames']
    if name in TURNIP:
        host += ['--env', TURNIP[name]]
    if name == 'tasks-home':
        host += ['--env', 'IDROID_CA_HOME=1']
    if name.startswith('xr') or name == 'tasks-home':
        host = ['--env', 'M2V_XR10_RENDER_AREA=' + str(int(name == 'xr'))] + host
    return {KERNEL: kernel + ('\n' + '\n'.join(extra) + '\n').encode(),
            HOST: ('\n'.join(host) + '\n').encode()}


def deploy(apk):
    # A mismatched signature or downgrade must fail, without clearing data.
    from zipfile import ZipFile
    tool = shutil.which('aapt2')
    if not tool:
        sdk = os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT')
        candidates = sorted(Path(sdk).glob('build-tools/*/aapt2')) if sdk else []
        if not candidates:
            raise ValueError('need Android build tools to verify APK identity')
        tool = str(candidates[-1])
    if dev.run(tool, 'dump', 'packagename', str(apk)).decode().strip() != dev.PKG:
        raise ValueError('different APK package')
    digest = dev.sha(apk)
    with ZipFile(apk) as archive:
        if 'lib/arm64-v8a/libikernel.so' not in archive.namelist():
            raise ValueError('not a complete iDroid APK')
    dev.foreground()
    result = dev.run('adb', 'install', '--no-incremental', '-r', str(apk))
    if b'Success' not in result or not dev.props()[-1].startswith(digest + ' '):
        raise RuntimeError('installed APK did not match the build')
    return digest


@contextmanager
def activate(args, trial):
    saved = {key: dev.read_config(key) for key in (KERNEL, HOST)}
    config = profile(args.profile, saved)
    if args.build:
        if args.apk.exists():
            raise ValueError('choose a fresh --apk output for the build')
        # The builder is explicitly chosen by the operator, never read from the trial.
        with (trial / 'build.log').open('wb') as log:
            subprocess.run([str(args.build.resolve())], check=True, stdout=log, stderr=subprocess.STDOUT,
                           env=dict(os.environ, HL_APK=str(args.apk.resolve())))
    changed = args.apk or args.cover_boot or args.profile != 'current'
    if args.apk:
        deploy(args.apk)
    try:
        if changed:
            dev.restart(config, args.cover_boot, installed=bool(args.apk))
        yield
    finally:
        if changed:
            dev.shell('cmd device_state state reset')
            if config != saved:
                # Restore even on focus loss. Do not bring the app back over another app.
                try:
                    dev.foreground()
                except RuntimeError:
                    for key, value in saved.items():
                        dev.write_config(key, value)
                    raise
                dev.restart(saved)
