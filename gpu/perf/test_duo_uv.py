# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from duo_uv import bridge_samples, read_row


ROW = ('m2v-passes start=1 ns=8 truncated=false '
       'R10x20/0#32,RGB10A82PXR10,Private,Clear+Store>1+0@0=2 '
       'R4x5/0#5,BGRA10XR,Private,DontCare+Store>1+0@0=4 '
       'dep=0:2:0:0 dep=57:1:0:0,r0.1,r6.1 '
       'uv=1:1:57:52:0:87:0x1:-0.2:0.4:0.1:0.9 '
       'uv=1:1:57:52:1:95:0x2:0:7:3:18 '
       'uvdesc=1:1:0:1:0:32:32 uvtexture=1:1:0:0:10x20 '
       'uvdesc=1:1:1:1:0:42:42 uvtexture=1:1:1:6:8x21 '
       'uvdraw=1:1:57:1-3:2-5:2,0.0,1.6 uvsource=1:1:0:0')


class UvTrace(unittest.TestCase):
    def test_bridge_requires_same_target_and_distinct_bound_texture(self):
        line = ROW + (' R10x20/0#32,RGB10A82PXR10,Private,Load+Store>0+0@0=2 '
                      'dep=0:3:1:0,r57.2 uvdraw=2:2:0:0-9:2-18:1,0.57 '
                      'uv=2:2:0:61:0:87:0x1:0:1:0:1 '
                      'uvdesc=2:2:0:1:0:11:11 uvtexture=2:2:0:57:4x5')
        row, = bridge_samples(line, '4x5')
        self.assertEqual(row['reads'][0]['bounds'], (-.2, .4, .1, .9))
        self.assertEqual(row['consumers'][0]['scissor'], (0, 9, 2, 18))
        self.assertEqual(row['consumers'][0]['omitted'], 1)
        self.assertEqual(row['first_binding'], 2)
        self.assertEqual((row['canvas_id'], row['middle_id']), (0, 57))
        self.assertEqual(row['interrupts'], [0, 0, 0])
        self.assertIsNone(row['middle_ns'])
        self.assertIsNone(row['reload_ns'])
        deps = ' '.join(word for word in line.split() if not word.startswith('uv'))
        costs, = bridge_samples(deps, '4x5')
        self.assertEqual((costs['middle_ns'], costs['reload_ns']), (4, 2))
        self.assertEqual((costs['reads'], costs['consumers']), ([], []))
        row, = bridge_samples(line.replace('uvsource=1:1:0:0', ''), '4x5')
        self.assertEqual(row['reads'], [])
        self.assertEqual(len(row['consumers']), 1)
        for old, new in [('false', 'true'), ('r57.2', 'r57.4'), ('0:3:1:0', '4:3:1:0'),
                         ('Load+Store', 'Clear+Store'), ('57:1:0:0', '57:1:0:1'),
                         ('r0.1', 'w0.1'), ('r57.2', 'd57.2'),
                         ('DontCare+Store', 'DontCare+DontCare'), ('0#5,', '1#5,')]:
            self.assertFalse(list(bridge_samples(line.replace(old, new), '4x5')))
        row, = bridge_samples(line.replace('11:11', '11:12'), '4x5')
        self.assertEqual(row['consumers'], [])

    def test_exact_source_and_other_bound_texture(self):
        draws, sources, samples = read_row(ROW + '\n')
        draw = draws[1, 1]
        self.assertEqual(draw.region, (1, 3, 2, 5))
        self.assertEqual(draw.omitted, 2)
        self.assertEqual(sources, {(1, 1): 0})
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0].texture, (0, 10, 20))
        self.assertEqual(samples[0].coordinates, (-0.2, 0.4, 0.1, 0.9))
        self.assertTrue(samples[0].xr10_source)
        self.assertEqual(samples[0].plane, 'color')
        self.assertEqual(samples[1].texture, (6, 8, 21))
        self.assertEqual(samples[1].operation, 95)
        self.assertFalse(samples[1].xr10_source)

    def test_requires_exact_descriptor_and_bound_hazard(self):
        for text in [
            ROW.replace('uvdesc=1:1:0:1:0:32:32 ', ''),
            ROW.replace('0:1:0:32:32', '0:1:0:32:33'),
            ROW.replace('0:1:0:32:32', '0:3:0:32:32'),
            ROW.replace('0:1:0:32:32', '0:1:0:0:0'),
            ROW.replace('uvtexture=1:1:0:0:', 'uvtexture=1:1:0:5:'),
        ]:
            with self.subTest(text=text):
                _, sources, samples = read_row(text)
                self.assertEqual(sources, {(1, 1): 0})
                self.assertIsNone(samples[0].texture)
                self.assertFalse(samples[0].xr10_source)

    def test_accepts_exact_separate_alpha_descriptor(self):
        _, _, samples = read_row(ROW.replace('0:1:0:32:32', '0:2:0:32:32'))
        self.assertTrue(samples[0].xr10_source)
        self.assertEqual(samples[0].plane, 'alpha')

    def test_does_not_infer_source_from_truncated_or_invalid_chain(self):
        for text in [
            ROW.replace('truncated=false', 'truncated=true'),
            ROW.replace('dep=0:2:0:0 ', ''),
            ROW.replace('uvsource=1:1:0:0', 'uvsource=1:1:1:0'),
            ROW.replace('R10x20/0#32,RGB10A82PXR10,Private,Clear+Store>1+0', 'C1x2x3'),
        ]:
            with self.subTest(text=text):
                _, sources, samples = read_row(text)
                self.assertFalse(sources)
                self.assertEqual(samples[0].texture, (0, 10, 20))
                self.assertFalse(samples[0].xr10_source)

    def test_ignores_bad_coordinate_row(self):
        for text in [
            ROW.replace('87:0x1:-0.2:0.4', '87:0x1:nan:0.4'),
            ROW.replace('87:0x1:-0.2:0.4', '87:0x1:0.8:0.4'),
            ROW.replace('uv=1:1:57:52:0', 'uv=1:1:58:52:0'),
        ]:
            with self.subTest(text=text):
                _, _, samples = read_row(text)
                self.assertEqual([sample.site for sample in samples], [1])
