# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from duo_passes import analyze, queue_windows


class PassTrace(unittest.TestCase):
    def test_queue_clips_overlaps_and_skips_partial_windows(self):
        # At 25 the previous pair covers 12..18, the other buffer
        # covers 18..22 and no sampled interval covers 22..25.
        rows = [(25, 33, 12, True), (15, 22, 8, False), (10, 18, 7, True),
                (17, 19, 8, True), (27, 30, 26, True)]
        self.assertEqual(list(queue_windows(rows)), [(13, 10, 6), (1, 1, 1)])

    def test_passes_are_not_command_buffers(self):
        header = 'm2v-passes start=15 ns=9500000 truncated=false recording=1 '
        draw = 'R1688x1902/0#5,RGB10A82PXR10,Private,Load+Store>0+0'
        scratch = '/1#8,RGBA16Float,Memoryless,DontCare+DontCare>1+0~2'
        row = header + draw + scratch + '@1=3000000 ' + draw + '@0=4200000'
        times, counts = analyze([row, row.replace('false', 'true')], '1688x1902')
        self.assertEqual(times['XR10'], [3, 4.2])
        self.assertEqual(times['XR10-buffer'], [9.5])
        self.assertEqual(counts, {'slots-2': 1, 'slots-1': 1, 'interruptions': 1})
        self.assertFalse(analyze([row], '780x1828')[0])

    def test_pair_requires_same_target_and_both_timestamps(self):
        header = 'm2v-passes start=1 ns=9000000 truncated=false '
        draw = 'R10x20/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=3000000'
        load = draw.replace('Clear', 'Load')
        row = header + draw + ' ' + load
        rows = [row, row.replace('#1', '#2', 1), row + ' ' + load,
                row.replace('3000000', '?', 1), row.replace('Clear', 'Load')]
        times, _ = analyze(rows, '10x20')
        self.assertEqual(times['XR10-pair'], [6])
        self.assertEqual(times['XR10-buffer'], [9] * 5)

    def test_only_ordered_pair_timestamps_count(self):
        row = ('m2v-passes start=6000000 ns=7000000 truncated=false recording=1000000 '
               'commit=2000000 scheduled=4000000 retiring=14000000 '
               'R10x20/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=3000000 '
               'R10x20/0#1,RGB10A82PXR10,Private,Load+Store>0+0@0=2000000')
        times, counts = analyze([row, row.replace('scheduled=4', 'scheduled=7')], '10x20')
        self.assertEqual(times['pair-record'], [1])
        self.assertEqual(times['pair-submit'], [2])
        self.assertEqual(times['pair-to-gpu'], [2])
        self.assertEqual(times['pair-reload'], [2, 2])
        self.assertEqual(counts['invalid-timeline'], 1)

    def test_standalone_reload_includes_prior_clear_and_other_work(self):
        def row(start, scheduled, fmt, action):
            return (f'm2v-passes start={start}000000 ns=3000000 truncated=false recording=1 '
                    f'commit=2 scheduled={scheduled}000000 retiring=20000000 '
                    f'R10x20/0#1,{fmt},Private,{action}+Store>1+0@0=2000000')
        rows = [row(10, 3, 'RGB10A82PXR10', 'Load'), row(2, 1, 'RGB10A82PXR10', 'Clear'),
                row(6, 4, 'BGRA8Unorm', 'Clear')]
        times, _ = analyze(rows, '10x20')
        self.assertEqual(times['single-clear'], [2])
        self.assertEqual(times['single-reload'], [2])
        self.assertEqual(times['canvas-wait'], [7])
        self.assertEqual(times['canvas-prior-xr'], [2])
        self.assertEqual(times['canvas-prior-other'], [3])
        self.assertEqual(times['canvas-uncovered'], [2])
        self.assertNotIn('queue-window', times)

    def test_missing_timestamps_are_not_zero(self):
        header = 'm2v-passes start=? ns=? truncated=false '
        draw = 'R10x20/0#99,RGBA8Unorm,Private,DontCare+Store>2+0@0='
        times, _ = analyze([header + draw + '?', header + draw + '250000'], '10x20')
        self.assertEqual(times, {'RGBA8': [.25]})


if __name__ == '__main__':
    unittest.main()
