# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from duo_cadence import sample, p95


class Cadence(unittest.TestCase):
    def test_display_and_swap_boundaries(self):
        rows = [f'duo cadence: display={panel} swap={i} submitted={i*210000} requested={i*400000}'
                for panel, i in [(1, 1), (1, 2), (0, 3), (1, 4), (1, 6)]]
        result = sample(rows, 1)
        self.assertEqual(result['submit'], [8.75])
        self.assertEqual(result['request'], [400000 / 24000])
        self.assertEqual(sample(rows, 0)['request'], [])

    def test_repeated_target_does_not_hide_submissions(self):
        rows = [f'duo cadence: display=0 swap={i} submitted={i*240000} requested=980000'
                for i in (1, 2)]
        result = sample(rows, 0)
        self.assertEqual(result['submit'], [10])
        self.assertEqual(result['request'], [])

    def test_stage_order_and_missing_fences(self):
        line = ('gpu-host: frame: op=swap surface=4 swap_ns=1000000 wait=1:2 '
                'state=drawn result=0x5 ns=2000000,2100000,2200000,2500000,4500000,4800000,5000000')
        result = sample([line, line.replace('drawn', 'pending'), line.replace('2200000', '0')], 0)
        self.assertEqual(result['queue'], [1])
        self.assertEqual(result['draw'], [2])
        self.assertEqual(result['total'], [4])
        self.assertEqual(p95(list(range(1, 21))), 19)


if __name__ == '__main__':
    unittest.main()
