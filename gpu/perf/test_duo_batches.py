# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from duo_batches import samples

ROW = ('m2v-passes start=3 ns=80 truncated=false '
       'R10x20/0#1,RGB10A82PXR10,Private,Load+Store>1+0@0=70 '
       'dep=51:17:2:0 batch=0:8:30:70 batch=0:16:55:70')


class Batches(unittest.TestCase):
    def test_residual(self):
        self.assertEqual(list(samples(ROW, '10x20')), [(('Load+Store', 17), [30, 25, 15])])
        self.assertFalse(list(samples(ROW, '10x21')))

    def test_incomplete(self):
        for old, new in [('false', 'true'), ('16:55', '16:20'), ('16:55', '16:71'),
                         ('@0', '@1'), ('16:55:70', '16:55:72'), ('17:', '24:'),
                         ('8:30', '9:30'), ('@0=70', '@0=?')]:
            with self.subTest(old=old, new=new):
                self.assertFalse(list(samples(ROW.replace(old, new), '10x20')))
