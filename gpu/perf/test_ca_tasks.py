# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
import struct
import unittest

from ca_lab import replay_clips, tasks
import hl_profile
import hl_scopes


def sample(version=2):
    extra = (4, 5, 200, 2, 0, 6, 201, 1, 0) if version == 2 else ()
    words = list(extra)
    for tag, args in [(1, ()), (4101, (12, 90, 30, 70)), (4103, (3, 6, 0, 8, 20)),
                      (4134, (50, 2) if version == 2 else ()), (4104, (3, 0, 6, 2)), (4, ())]:
        words.extend((tag | len(args) << 16, 90 + len(words), *args))
    magic = int.from_bytes(f'CATASK{version}'.encode(), 'little')
    return (tasks.HEADER.pack(magic, 20+len(words), 1, 80, 9, 20, 780, 1828, 550, 1, 2, 1,
                              1536, 0, 0, 0, 0., 0., 0., 0.) +
            struct.pack(f'<{len(words)}Q', *words))


class RealTasks(unittest.TestCase):
    def test_versions(self):
        for version in (1, 2):
            p, = tasks.parse(sample(version))
            self.assertEqual(p.tid, 4 if version == 2 else 0)
            self.assertEqual(replay_clips.boxes(p), [(12, 90, 42, 160)]*2)
            self.assertEqual(p.ops[3][-1], (50, 2) if version == 2 else ())
            self.assertEqual(len(p.auxiliary), 8 if version == 2 else 0)

    def test_short_record_duplicate_serial_or_mixed_format(self):
        data = sample()
        for broken in [b'', data[:160], data[:-1], data+data, sample(1)+data,
                       bytes(8)+data[8:], data[:8]+struct.pack('<Q', 22)+data[16:]]:
            with self.assertRaises(ValueError):
                list(tasks.parse(broken))

    def test_strict_missing_state_and_geometry(self):
        p, = tasks.parse(sample())
        for item in [replace(p, flags=1), replace(p, level=1), replace(p, store=0),
                     replace(p, fmt=100), replace(p, ops=p.ops[:1]+p.ops[2:]),
                     replace(p, ops=p.ops[:2]+((4110, 100, ()),)+p.ops[2:]),
                     replace(p, ops=p.ops[:1]+((4101, 100, (781, 0, 2, 1)),)+p.ops[2:])]:
            self.assertIsNone(replay_clips.boxes(item))

    def test_timing_coverage(self):
        batch = [(780, 1828, 3, 2, [(1, 2, 3, 4)]*33)]
        self.assertEqual(len(replay_clips.pack(batch, 1)), 24 + 16*33)
        line = 'clips 0 1 33 1425840 26 6000 2851680'
        self.assertTrue(replay_clips.checked([line], batch, 1, True))
        for invalid in [[], [line, line], [line.replace('6000', '0')], [line.replace('33', '32')]]:
            with self.assertRaises(ValueError):
                replay_clips.checked(invalid, batch, 1, True)

    def test_isolated_profile(self):
        saved = {'ikernel.args': None, 'gpu-host.args': None}
        config = hl_profile.profile('tasks', saved)
        self.assertIn(b'--only\nbackboardd\n--guest-env\nIDROID_CA_TASKS=1', config['ikernel.args'])
        self.assertIn(b'M2V_TRACE_PASSES=1:deps', config['gpu-host.args'])
        self.assertNotIn(b'IDROID_CA_TASKS', hl_profile.profile('baseline', saved)['ikernel.args'])

    def test_cpu_scope_validation(self):
        good = hl_scopes.ROW.pack(2, 3, 4, 5, 6)
        self.assertEqual(list(hl_scopes.scopes(good)), [('commit', 3, 4, 5, 6)])
        for buf in [good[1:], hl_scopes.ROW.pack(9, 3, 4, 5, 6), hl_scopes.ROW.pack(1, 3, 7, 5, 6)]:
            with self.assertRaises(ValueError):
                list(hl_scopes.scopes(buf))

    def test_thread_identity_counter_rollbacks_and_sampling_holes(self):
        lines = ['1 20 25 5 8 0', 'scan 1 2', '5000001 20 25 3000005 1000008 futex']
        threads, _ = hl_scopes.sampled_cpu(lines, [20])
        samples = threads[20, 25]
        row = hl_scopes.thread_interval(samples, 1, 5000001)
        self.assertEqual([row['run_ms'], row['runnable_delay_ms']], [3, 1])
        self.assertIsNone(hl_scopes.thread_interval(samples, 1, 60000000))
        for bad in ['10 20 25 6 9 0', '9999999 20 25 3 4 0', '9999999 100 25 3 4 0']:
            with self.assertRaises(ValueError):
                hl_scopes.sampled_cpu([*lines, bad], [20])

    def test_home_intervals_and_profile(self):
        buf = hl_scopes.HOME_ROW.pack(1, 2, 900, 980)
        self.assertEqual(hl_scopes.home_times(buf)['cells'], [(900, 980)])
        detailed = hl_scopes.HOME_ROW.pack(1, 0x1901, 10, 50) + hl_scopes.HOME_ROW.pack(1, 0x2801, 75, 95)
        sample = hl_scopes.home_times(detailed)
        self.assertEqual(sample['cells/taller_than_window/prefetch_only'], [(10, 50)])
        self.assertEqual(sample['cells/within_window/equal'], [(75, 95)])
        for data in [buf[:-1], hl_scopes.HOME_ROW.pack(1, 2, 980, 900)]:
            with self.assertRaises(ValueError):
                hl_scopes.home_times(data)
        config = hl_profile.profile('tasks-home', {'ikernel.args': None, 'gpu-host.args': None})
        self.assertIn(b'M2V_XR10_RENDER_AREA=0', config['gpu-host.args'])

    def test_compact_table_bound(self):
        selected = [(780, 1828, 3, 2, [(0, 0, 780, 1828)]*32)]
        for n in (1, 65**2):
            replay_clips.checked([f'clips 0 2 32 1425840 15 403 {n}'], selected, 2, True)
        for n in (0, 65**2+1):
            with self.assertRaises(ValueError):
                replay_clips.checked([f'clips 0 2 32 1425840 15 403 {n}'], selected, 2, True)
