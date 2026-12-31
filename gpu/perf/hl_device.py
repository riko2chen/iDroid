# SPDX-License-Identifier: GPL-3.0-or-later
"""One exclusive USB device, local evidence only. No changes to Android settings."""
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time

from hl_metrics import analyze

HERE = Path(__file__).resolve().parent
PKG = 'dev.idroid.panel'
ACTIVITY = PKG + '/.MainActivity'
FILES = 'files/duo/'
RUN = 'run-as ' + PKG + ' '
CLOCK = '/data/local/tmp/idroid-hl-' + str(os.getpid())


def run(*args, **opts):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=opts.pop('timeout', 120),
                          **opts).stdout


def shell(cmd):
    return run('adb', 'shell', '-T', cmd).decode(errors='replace').strip()


def foreground():
    result = shell('dumpsys window | grep mCurrentFocus')
    if not re.search(r'dev\.idroid\.panel/(dev\.idroid\.panel)?\.MainActivity[ }]', result):
        raise RuntimeError('iDroid lost focus')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@contextmanager
def usb(serial):
    """Serialize both offscreen replays and foreground trials on a device."""
    if not re.fullmatch('[A-Za-z0-9._-]+', serial):
        raise ValueError('expected USB serial')
    devices = run('adb', 'devices', '-l').decode().splitlines()
    if not any(row.split()[:2] == [serial, 'device'] and 'usb:' in row for row in devices):
        raise RuntimeError('specific authorized USB transport required')
    os.environ['ANDROID_SERIAL'] = serial
    with open(Path(tempfile.gettempdir()) / ('idroid-hl-' + serial + '.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@contextmanager
def exclusive(serial, helper):
    with usb(serial):
        foreground()
        if shell('getprop ro.product.model') != 'V2436A':
            raise RuntimeError('unknown screen geometry')
        if shell('cmd device_state print-state') != '1':
            raise RuntimeError('start on the unfolded display')
        shell('test ! -e ' + CLOCK)
        try:
            run('adb', 'push', str(helper), CLOCK)
            shell('chmod 755 ' + CLOCK)
            if not shell(CLOCK).isdigit():
                raise RuntimeError('clock helper failed')
            yield
        finally:
            shell('cmd device_state state reset; unlink ' + CLOCK)


def props():
    return shell('getprop ro.build.fingerprint; dumpsys package ' + PKG +
                 ' | grep versionName; pm path ' + PKG + ' | head -1 | cut -d: -f2 | xargs sha256sum').splitlines()


def environment():
    return shell('cmd device_state print-state; wm size; pidof ' + PKG +
                 '; head -1 /proc/stat; cat /sys/class/kgsl/kgsl-3d0/gpubusy 2>/dev/null; '
                 'dumpsys thermalservice | grep "Thermal Status"; '
                 'dumpsys battery | grep -E "^[[:space:]]*(Charge counter|voltage|temperature|level|AC powered):"; '
                 'dumpsys meminfo ' + PKG + ' | grep "TOTAL PSS"; '
                 'grep -E "MemAvailable|SwapFree" /proc/meminfo').splitlines()


def capture(path):
    from hl_visual import inspect_image
    foreground()
    size = shell('wm size')
    side = {'2200x2480': '3', '1172x2748': '4'}.get(size.split()[-1])
    if not side:
        raise RuntimeError('unexpected screen geometry')
    data = run('adb', 'exec-out', 'screencap', '-p', '-d', '463094668500680000' + side)
    foreground()
    path.write_bytes(data)
    return dict(inspect_image(path), file=path.name, sha256=sha(path))


def panel(inner):
    foreground()
    shell('cmd device_state state ' + ('reset' if inner else '0'))
    time.sleep(6)
    if shell('cmd device_state print-state') != str(int(inner)):
        raise RuntimeError('panel transition incomplete')
    foreground()


def read_config(name):
    path = FILES + name
    if shell(RUN + 'test -e ' + path + ' && echo yes || echo no') == 'yes':
        return run('adb', 'exec-out', 'run-as', PKG, 'cat', path)
    return None


def write_config(name, data):
    path = FILES + name
    if data is None:
        shell(RUN + 'test ! -e ' + path + ' || ' + RUN + 'unlink ' + path)
    else:
        run('adb', 'shell', '-T', RUN + 'sh -c ' + shlex.quote('cat > ' + path), input=data)
    if data != read_config(name):
        raise RuntimeError('failed to verify ' + name)


def restart(config, cover=False, installed=False):
    if not installed:
        foreground()
    shell('am force-stop ' + PKG)
    try:
        for name, value in config.items():
            write_config(name, value)
        shell('cmd device_state state ' + ('0' if cover else 'reset'))
        time.sleep(2)
    finally:
        shell('am start -W -n ' + ACTIVITY)
    time.sleep(60)
    foreground()


def _file(log):
    return FILES + log + '.log'


@contextmanager
def sample_cpu(directory):
    helper = os.getenv('IDROID_CA_SCHED_HELPER')
    if not helper or b'IDROID_CA_TASKS=1' not in (read_config('ikernel.args') or b'').splitlines():
        yield
        return
    uid = shell(RUN + 'id -u')
    rows = shell("ps -A -o UID,PID,CMD | grep -E '(SpringBoard|backboardd)$'").splitlines()
    ids = []
    for cmd in ['SpringBoard', 'backboardd']:
        pids = [parts[1] for row in rows if len(parts := row.split()) == 3 and
                parts[0] == uid and parts[2] == cmd and parts[1].isdigit()]
        if len(pids) != 1:
            raise RuntimeError('ambiguous or absent guest process ' + cmd)
        ids += pids
    scratch = shell(RUN + 'mktemp -d files/ca-hl.XXXXXXXX')
    if not re.fullmatch(r'files/ca-hl\.[A-Za-z0-9]{8}', scratch):
        raise RuntimeError('unexpected app scratch path')
    dest = scratch + '/sample'
    try:
        run('adb', 'shell', '-T', RUN + 'sh -c ' + shlex.quote(f'cat > {dest} && chmod 700 {dest}'),
            input=Path(helper).read_bytes())
        digest = sha(helper)
        if shell(RUN + 'sha256sum ' + dest).split()[0] != digest:
            raise RuntimeError('CPU sampler upload failed')
        (directory/'sched-pids').write_text(' '.join(ids + [digest]))
        with (directory/'sched.log').open('wb') as out, subprocess.Popen(
                ['adb', 'exec-out', 'run-as', PKG, dest, *ids], stdout=out) as proc:
            try:
                yield
            finally:
                if proc.wait(timeout=37):
                    raise RuntimeError('CPU sampler failed')
        if not (directory/'sched.log').stat().st_size:
            raise RuntimeError('empty CPU samples')
    finally:
        shell(RUN + 'rm -rf ' + scratch)


@contextmanager
def capture_tasks(directory, inner):
    if b'IDROID_CA_TASKS=1' not in (read_config('ikernel.args') or b'').splitlines():
        yield
        return
    panel = 'inner' if inner else 'cover'
    with ExitStack() as stack:
        stack.enter_context(_capture_file(directory/'metal-tasks.bin', panel))
        stack.enter_context(_capture_file(directory/'metal-cpu.bin', 'cpu'))
        if b'IDROID_CA_HOME=1' in (read_config('gpu-host.args') or b'').splitlines():
            stack.enter_context(_capture_file(directory/'home-time.bin', 'home'))
        yield


@contextmanager
def _capture_file(destination, suffix):
    path = FILES + 'root/private/var/tmp/idroid-ca-' + suffix + '.bin'
    # Never overwrite an earlier recording. The observer only appends while
    # this regular file exists. Move it out of reach before reading.
    saved = path + '.saved'
    shell(RUN + 'sh -c ' + shlex.quote(f'umask 077; set -C; test ! -e {saved} && test ! -e {path} && : > {path}'))
    try:
        yield
    finally:
        shell(RUN + f'mv {path} {saved}')
        try:
            data = run('adb', 'exec-out', 'run-as', PKG, 'cat', saved)
            destination.write_bytes(data)
            if not data:
                raise RuntimeError('empty diagnostic capture ' + destination.name)
        finally:
            shell(RUN + 'unlink ' + saved)


def drag(directory, inner, plan, vertical=False):
    foreground()
    tag = 'duo-inner' if inner else 'duo-cover-gpu'
    mode = str(int(inner))
    if shell('cmd device_state print-state') != mode:
        raise RuntimeError('panel changed before replay')
    pid = shell('pidof ' + PKG)
    offsets = {k: int(shell(RUN + 'stat -c %s ' + _file(k))) for k in ('gpu-host', 'ikernel')}
    env = dict(os.environ, IDROID_TRACE_GLASS='1', IDROID_REQUIRE_HISTORY='1',
               IDROID_DRAG_PLAN=plan, IDROID_DRAG_CLOCK=CLOCK,
               IDROID_DRAG_AXIS='vertical' if vertical else 'horizontal')
    sf = directory / 'present.log'
    with sample_cpu(directory), capture_tasks(directory, inner):
        sf.write_bytes(run('bash', str(HERE / 'app-drag.sh'), tag, '850', env=env))
    time.sleep(.3)
    foreground()
    if pid != shell('pidof ' + PKG) or shell('cmd device_state print-state') != mode:
        raise RuntimeError('process or panel changed during replay')
    for key, pattern in [('gpu-host', 'm2v-passes|frame: op=swap|delivery:|glass:|live refresh'),
                         ('ikernel', 'duo cadence|duo queue:|frames:|framebuffer:|ca demand|jetsam:')]:
        end = int(shell(RUN + 'stat -c %s ' + _file(key)))
        if end < offsets[key]:
            raise RuntimeError('log rotated')
        command = (RUN + f'tail -c +{offsets[key] + 1} ' + _file(key) +
                   ' | grep -E ' + shlex.quote(pattern) + ' || true')
        (directory / key).write_bytes(run('adb', 'exec-out', command))
    options = read_config('gpu-host.args') or b''
    settings = [line for line in options.splitlines() if line.startswith(b'M2V_TRACE_PASSES=')]
    mode = 'other'
    if settings == [b'M2V_TRACE_PASSES=1']:
        mode = 'full'
    elif settings == [b'M2V_TRACE_PASSES=1:deps']:
        mode = 'dependencies'
    (directory / 'pass-coverage').write_text(mode)
    return analyze(sf, directory / 'gpu-host', directory / 'ikernel', inner)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None
