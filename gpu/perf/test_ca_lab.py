# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from ca_lab import benchmark


def sample(android):
    lines = ['offscreen']
    for i in range(48):
        if i % 8 in (4, 6):
            continue
        valid = int(i % 16 != 0 and i % 8 not in (5, 7))
        tiles = 0 if i % 8 == 1 else 10
        stamp = ' 20' if android and tiles else ''
        lines.append(f'timing 9 {i} {valid} {tiles} 4 200{stamp}')
    return lines + ['Duo guest seed=9 checked=36 fallback=12 full=15']


class Replay(unittest.TestCase):
    def test_only_android_active_frames_carry_gpu_time(self):
        for android in (True, False):
            lines = sample(android)
            device, rows = benchmark.checked(lines, 9, 'test', android)
            self.assertEqual((device, len(rows)), ('offscreen', 36))
            with self.assertRaises(ValueError):
                benchmark.checked(lines, 9, 'test', not android)

    def test_incomplete_or_invalid_gpu_timing(self):
        lines = sample(True)
        for i, row in [(1, lines[1][:-3]), (1, lines[1][:-3] + ' 201'),
                       (1, lines[1][:-3] + ' 0'), (2, lines[2] + ' 20'),
                       (2, lines[1]), (-1, 'unexpected fallback')]:
            with self.subTest(i=i, row=row), self.assertRaises(ValueError):
                changed = lines.copy()
                changed[i] = row
                benchmark.checked(changed, 9, 'test', True)

    def test_turnip_requires_mesa_driver_id(self):
        lines = sample(True)
        turnip = 'vulkan-driver 18 123 turnip Mesa test'
        vendor = 'vulkan-driver 8 456 Qualcomm proprietary'
        self.assertEqual(benchmark.driver_identity([*lines, turnip], True),
                         (18, 123, 'turnip Mesa test'))
        self.assertEqual(benchmark.driver_identity([*lines, vendor], False),
                         (8, 456, 'Qualcomm proprietary'))
        self.assertIsNone(benchmark.driver_identity(lines, False))
        for markers in [[], [vendor], [vendor, turnip]]:
            with self.subTest(markers=markers), self.assertRaises(ValueError):
                benchmark.driver_identity([*lines, *markers], True)
