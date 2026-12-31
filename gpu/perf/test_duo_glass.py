# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from duo_glass import collect, measure


class Glass(unittest.TestCase):
    def test_exact_pair_and_missing_fences(self):
        groups, *feedback = collect([
            'delivery: seq=1 swap=2 sent=100',
            'delivery: seq=2 swap=3 sent=200',
            'delivery: seq=3 swap=4 sent=300',
            'delivery: seq=4 swap=5 sent=0',
            'frame: op=swap surface=7 swap_ns=200 wait=2:1 release=3:2 swap=4 seq=10 state=drawn ns=0',
            'display-trace: seq=3 start=301 end=401 skip=0 had=1',
            'display-trace: seq=2 start=205 end=207 skip=0 had=1',
            'display-unlatched: seq=2',
            'glass: seq=1 swap=3 ns=400 lead=2 ready_age=5',
            'glass: seq=2 swap=3 ns=0 lead=0 ready_age=0',
            'glass: seq=3 swap=4 ns=6000300 lead=200 ready_age=4000000',
            'glass: seq=4 swap=5 ns=6000400 lead=200 ready_age=4000000',
            'sf: ns=6000300', 'sf: ns=6000300',
            'display-trace: seq=1 start=105 end=108 skip=1 had=1',
            'display-trace: seq=4 start=50 end=75 skip=0 had=1',
        ])
        result = measure([groups[0][1]], *feedback)
        self.assertEqual(result['sent'], 4)
        self.assertEqual(result['matched'], 1)
        self.assertEqual(result['skips'], (1, 3))
        self.assertEqual(result['latency'], [6])
        self.assertEqual(result['transit'], [2])
        self.assertEqual(result['unlatched'], 1)
        self.assertEqual(result['total'], [6.0001])
        self.assertEqual(result['apply'], [.000002, .0001])

    def test_separate_rate_windows_and_shared_present_times(self):
        lines = []
        for seq, (rate, ns) in enumerate([(120, 9), (0, 9), (0, 18), (60, 35), (120, 44)]):
            if rate:
                lines.append(f'the display: live refresh {rate}.0 Hz')
            lines.extend([f'delivery: seq={seq} swap=1 sent=100',
                          f'glass: seq={seq} swap=1 ns={ns * 1000000} lead=0 ready_age=0'])
        groups, *feedback = collect(lines)
        result = measure([g for hz, g in groups if hz == 120], *feedback)
        self.assertEqual(result['gaps'], [9])
        self.assertEqual(result['distinct'], 3)
        self.assertEqual(result['timed'], 4)
        self.assertIsNone(result['matched'])
        with self.assertRaises(ValueError):
            collect(lines * 2)
