# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from duo_dependencies import classify
from hl_footprint import observe, split_points

ROW = ('m2v-passes start=3 ns=8 truncated=false '
       'R10x20/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=2000000 '
       'R4x4/0#2,BGRA10XR,Private,Clear+Store>1+0@0=200000 '
       'R2x2/0#3,BGRA10XR,Private,Clear+Store>1+0@0=100000 '
       'R10x20/0#1,RGB10A82PXR10,Private,Load+Store>0+0@0=1500000 '
       'dep=51:2:0:0 dep=52:1:0:0,r51.1 dep=53:1:0:0,r52.1 dep=51:8:2:0,r53.3')


class Dependencies(unittest.TestCase):
    def test_single_intervening_producer_is_only_a_diagnostic(self):
        row = ('m2v-passes start=3 ns=8 truncated=false '
               'R10x20/0#1,RGB10A82PXR10,Private,Load+Store>0+0@0=2000000 '
               'R4x4/0#2,RGBA16Float,Private,Clear+Store>1+0@0=200000 '
               'R10x20/0#1,RGB10A82PXR10,Private,Load+Store>0+0@0=1500000 '
               'dep=51:2:1:0,r53.1 dep=0:2:0:0 dep=51:8:2:0,r0.1')
        self.assertEqual(list(split_points(row, '10x20')), [('R4x4', 1)])
        report = observe([row, row.replace('r0.1', 'r0.4')], '10x20')
        self.assertEqual(report['isolated_producers'], 2)
        self.assertEqual(report['consumed_at_first_draw'], 1)
        for old, new in [('false', 'true'), ('@0', '@1'), ('r53', 'r0'),
                         ('r53', 'w83'), ('r0.1', 'r0.9'), ('r0.1', 'b0.1'),
                         ('r0.1', 'r17.1'), ('2:0:0 ', '2:0:0,r51.1 '),
                         ('2:0:0 ', '2:0:1 '), ('2:0:0 ', '2:1:0 '),
                         ('dep=0:', 'dep=51:'), ('dep=51:8', 'dep=52:8'),
                         ('Clear+Store', 'Load+Store'), ('>1+0', '>1+0/1#3')]:
            with self.subTest(old=old, new=new):
                self.assertFalse(list(split_points(row.replace(old, new), '10x20')))

    def test_transitive(self):
        self.assertEqual(classify(ROW, '10x20'), ('chain', (('R4x4', 'R2x2'), 3, 8, 2, 3.8)))
        self.assertIsNone(classify(ROW, '20x10'))
        self.assertEqual(classify(ROW.replace('51', '0'), '10x20')[0], 'chain')
        self.assertEqual(classify(ROW.replace('53', '52'), '10x20')[0], 'chain-shared-id')

    def test_disconnected(self):
        self.assertEqual(classify(ROW.replace('r52', 'w52'), '10x20')[0], 'both edges')
        self.assertEqual(classify(ROW.replace('r51', 'd51'), '10x20')[0], 'feeds second')
        self.assertEqual(classify(ROW.replace('r53', 'r51'), '10x20')[0], 'reads first')

    def test_reject_partial(self):
        for row in [ROW.split(' dep=')[0], ROW.replace(':0,r51', ':1,r51')]:
            self.assertEqual(classify(row, '10x20')[0], 'incomplete')
        self.assertEqual(classify(ROW.replace('dep=53', 'dep=52').replace('r52.1', 'r70.1'), '10x20')[0], 'reused target')
        self.assertIsNone(classify(ROW.replace('false', 'true'), '10x20'))

    def test_multiple_reloads(self):
        from duo_dependencies import reloads
        head, tail = ROW.split(' dep=', 1)
        extra = head[head.rindex(' R10x20'):]
        row = head + extra * 2 + ' dep=' + tail + ' dep=51:1:0:0 dep=88:1:0:0'
        self.assertIsNone(classify(row, '10x20'))
        self.assertEqual([k for k, _ in reloads(row, '10x20')],
                         ['chain', 'unresolved', 'different or unknown target'])
        self.assertEqual(list(reloads(row.replace('false', 'true'), '10x20')), [])
        self.assertEqual(list(reloads(head, '10x20')), [('incomplete', None)])
