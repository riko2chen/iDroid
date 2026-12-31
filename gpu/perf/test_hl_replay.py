# SPDX-License-Identifier: GPL-3.0-or-later
import csv
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from hl_pack import pack

TRACE = """HLGPU1
home 1 1000000 30000000 2 30000000 2
2000000 1000000 12000000 15000000 1 0 7000000 0
15000000 6000000 6000000 22000000 0 1 0 5000000
"""


class NativeReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("c++"):
            raise unittest.SkipTest("need a C++20 compiler")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.exe = cls.root / "replay"
        subprocess.run(["c++", "-std=c++20", Path(__file__).with_name("hl_replay.cpp"),
                        "-o", cls.exe], check=True)

    def replay(self, data, fail=False):
        path = self.root / "sample"
        path.write_text(data)
        finished = subprocess.run([self.exe, path], capture_output=True, text=True)
        if fail:
            self.assertNotEqual(finished.returncode, 0)
            return
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return list(csv.DictReader(finished.stdout.splitlines()))

    def test_gap_preserved_after_work_reduction(self):
        scores = self.replay(TRACE)
        self.assertEqual(len(scores), 3)
        for row in scores:
            self.assertEqual(float(row['busy_ms']), 9)
            self.assertEqual(float(row['no_xr_ms']), 3)
            self.assertEqual(float(row['mean_wait_ms']), 5)
            self.assertEqual(float(row['no_clear_wait_ms']), 1.5)
            # Neither job had a completion available when it was scheduled.
            self.assertEqual(float(row['work_mae_ms']), 9)
            self.assertEqual(row['false_negative'], '2')

    def test_reject_ambiguous_order_and_invalid_budget(self):
        for a, b in [('15000000 6000000', '13000000 6000000'),
                     ('15000000 6000000', '15000000 1000000'),
                     ('7000000 0', '13000000 0'), ('22000000', '18000000')]:
            self.replay(TRACE.replace(a,b), fail=True)

    def test_pack_only_full_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'pass-coverage').write_text('other')
            with self.assertRaises(ValueError):
                pack(root, True)
            (root / 'pass-coverage').write_text('full')
            (root / 'present.log').write_text('input_start 1\ninput_end 30000001\n')
            host = ('frame: op=swap id=1 swap_ns=1000000 id=1 swap=1 a state=drawn ok\n'
                    'm2v-passes start=2000000 ns=12000000 truncated=false recording=1 commit=2 '
                    'scheduled=1000000 retiring=15000000 '
                    'R1688x1902/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=7000000\n'
                    'frame: op=swap id=1 swap_ns=30000000 id=1 swap=2 a state=drawn ok\n')
            (root / 'gpu-host').write_text(host)
            self.assertIn(' 1 0 7000000 0', pack(root, True))
            (root / 'gpu-host').write_text(host.replace('truncated=false','truncated=true'))
            with self.assertRaises(ValueError):
                pack(root, True)
