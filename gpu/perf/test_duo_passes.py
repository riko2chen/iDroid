# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from duo_passes import analyze


class PassTrace(unittest.TestCase):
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

    def test_missing_timestamps_are_not_zero(self):
        header = 'm2v-passes start=? ns=? truncated=false '
        draw = 'R10x20/0#99,RGBA8Unorm,Private,DontCare+Store>2+0@0='
        times, _ = analyze([header + draw + '?', header + draw + '250000'], '10x20')
        self.assertEqual(times, {'RGBA8': [.25]})


if __name__ == '__main__':
    unittest.main()
