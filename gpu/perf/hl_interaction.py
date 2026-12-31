# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixture-guarded Settings launches, exits and layout transitions."""
import importlib.util
import random
import shlex
import time

import hl_device as dev
from hl_metrics import presented

spec = importlib.util.spec_from_file_location('transition', dev.HERE / 'app-transition.py')
transition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transition)


def settings_plan(split, seed, inner):
    x = 18 if inner else 52
    rng = random.Random(f'{split}/{seed}/scroll')
    rows = []
    for ms in (420, 850, 1350) * 2:
        span = 25 if split == 'fixed' else rng.randint(17, 28)
        for a, b in ((50+span, 50-span), (50-span, 50+span)):
            rows.append(f'{ms}/{a}/{b}/{x}')
    return ','.join(rows)


def check(directory, row, name, kinds):
    seen = dev.capture(directory / (name + '.png'))
    row['screenshots'].append(seen)
    if seen['issues'] or seen['kind'] not in kinds:
        raise ValueError('unexpected layout at ' + name + ': ' + repr(seen))
    return seen


def transition_trace(directory, key, tap):
    dev.foreground()
    labels = dict(tap_x=0, tap_y=0, clock=dev.CLOCK, layer='', window=2600, quiet_retries=6,
                  action='skip' if tap else 'exit_only')
    if tap:
        labels.update(tap_x=tap[0], tap_y=tap[1])
    variables = ''.join(f'{k}={shlex.quote(str(v))}\n' for k,v in labels.items())
    script = transition.CAPTURE
    raw = dev.run('adb', 'shell', '-T', 'sh', '-s', input=(variables + script).encode()).decode()
    (directory / (key + '.log')).write_text(raw)
    dev.foreground()
    [(phase, snapshots, started)] = transition.phases(raw.splitlines())
    if phase != ('open' if tap else 'exit') or not started:
        raise ValueError('unexpected transition measurement')
    try:
        stamps, prior = transition.transition_frames(snapshots, started)
        metrics = presented(stamps)
        metrics.update(command_to_first_ms=round((stamps[0]-started) / 1e6, 3), prior=prior)
        return metrics
    except ValueError as exc:
        return dict(unavailable=str(exc))


def preferences_processes():
    # Check only executable mapping names of the app's own guest processes.
    # Do not capture addresses, memory contents or the full list of mappings.
    query = r'''for p in $(pidof libikernel.so); do
        grep -q '/Applications/Preferences.app/Preferences$' /proc/$p/maps 2>/dev/null
        case $? in 0) echo "$p";; 2) echo unavailable;; esac
    done'''
    found = dev.shell(dev.RUN + 'sh -c ' + shlex.quote(query)).split()
    if 'unavailable' in found:
        return None
    return set(found)


def settings(directory, row, inner, fold):
    kind = 'inner-settings' if inner else 'cover-settings'
    other = 'cover-settings' if inner else 'inner-settings'
    frames = row['transitions'] = {}
    for attempt in ('first', 'repeat'):
        before = preferences_processes()
        home = check(directory, row, attempt + '-target',
                     ['inner-grids', 'inner-today'] if inner else ['cover-home'])
        if home['issues'] or not home['settings_xy']:
            raise RuntimeError('Settings icon not confirmed')
        frames[attempt] = transition_trace(directory, attempt, home['settings_xy'])
        check(directory, row, attempt, [kind])
        after = preferences_processes()
        state = 'unknown'
        if after and before is not None:
            if not before:
                state = 'process-cold'
            elif after == before:
                state = 'process-warm'
        frames[attempt]['launch'] = state
        if attempt == 'repeat':
            if fold:
                for dest, expected in [(not inner, other), (inner, kind)]:
                    dev.panel(dest)
                    check(directory, row, 'switched-' + expected, [expected])
            row['metrics'] = dev.drag(directory, inner, row['plan'], vertical=True)
            time.sleep(2)
            check(directory, row, 'scrolled', [kind])
        frames[attempt + '-exit'] = transition_trace(directory, attempt + '-exit', None)
        check(directory, row, attempt + '-home', ['inner-grids', 'inner-today'] if inner else ['cover-home'])
    if any('unavailable' in item for item in frames.values()):
        raise ValueError('untrusted transition timing')
