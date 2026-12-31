# SPDX-License-Identifier: GPL-3.0-or-later
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import hl_metrics as metrics
import hl_profile as profiles
from hl_review import compare
from hl_trial import gestures, telemetry


class Evaluation(unittest.TestCase):
    def test_distinct_intervals_and_tail(self):
        v = metrics.presented([1, 1, 0, 2**63 - 1, 10000001, 30000001])
        self.assertEqual(v['gap_ms']['p50'], 15)
        self.assertEqual(v['low1'], 50)
        self.assertEqual(v['fps'], 66.67)
        with self.assertRaises(ValueError):
            metrics.presented([0, 1, 1])
        self.assertEqual(metrics.union([(3, 7), (2, 4), (6, 7), (8, 15)], 3, 10), 6)

    def test_whole_input_window(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'present.log'
            trace = ('input_start 10000000\ninput_end 110000000\n'
                     'sf: ns=60000000\nsf: ns=50000000\nsf: ns=60000000\n')
            path.write_text(trace)
            m = metrics.analyze(path, None, None, False)
            self.assertEqual(m['window_fps'], 20)
            self.assertEqual(m['fps'], 100)
            self.assertEqual(m['command_to_first_ms'], 40)
            path.write_text(trace + 'sf: ns=50000\n')
            with self.assertRaises(ValueError):
                metrics.analyze(path, None, None, True)

    def test_partial_probes_are_not_per_frame_cost(self):
        lines = ['frame: op=swap id=1 swap_ns=10 id=2 swap=3 a state=drawn ok',
                 'm2v-passes start=20 ns=10 truncated=false recording=1 commit=2 scheduled=3 retiring=31 '
                 'R5x5/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=9',
                 'frame: op=swap id=1 swap_ns=32 id=2 swap=4 a state=drawn ok']
        self.assertEqual(metrics.gpu(lines, '5x5')['xr10_per_swap'], 1)
        lines[1] += ' uvdraw=1'
        self.assertNotIn('busy_ms', metrics.gpu(lines, '5x5'))

    def test_binding_budget_uses_whole_intervals_and_rejects_partial_sums(self):
        def swap(i):
            return f'frame: op=swap id=1 swap_ns={i*10000000} id=2 swap={i} a state=drawn ok'
        row = ('m2v-passes start=11000000 ns=6000000 truncated=false '
               'recording=1 commit=2 scheduled=3 retiring=18000000 '
               'R4x4/0#2,BGRA10XR,Private,Clear+Store>1+0@0=200000 '
               'R5x5/0#3,RGB10A82PXR10,Private,Load+Store>0+0@0=2000000 '
               'R5x5/0#3,RGB10A82PXR10,Private,Load+Store>0+0@0=3000000 '
               'dep=9:1:0:0,r7.1 dep=7:8:0:0,r9.2 dep=7:8:0:0')
        def costs(line):
            return metrics.gpu([swap(1), line, swap(2), swap(3)], '5x5')
        self.assertTrue(costs(row)['probe'])
        self.assertEqual(costs(row)['reload_bindings'],
                         {'prefix chain': dict(count=1, ms_per_swap=1),
                          'unresolved': dict(count=1, ms_per_swap=1.5)})
        self.assertNotIn('reload_bindings', costs(row.replace('=3000000 ', '=? ')))
        self.assertNotIn('top_reload_chains', costs(row))
        chain = row.replace('R4x4', 'R5x5/0#3,RGB10A82PXR10,Private,Clear+Store>1+0@0=300000 R4x4')
        chain = chain.replace('dep=9', 'dep=7:1:0:0 dep=9')
        self.assertEqual(costs(chain)['top_reload_chains'],
                         [dict(sizes=['R4x4'], count=1, ms_per_swap=1)])
        self.assertNotIn('top_reload_chains', costs(chain.replace('=3000000 ', '=? ')))
        self.assertNotIn('reload_paths', costs(row.replace('=3000000 ', '=? ')))
        scratch = '/1#7,RGBA16Float,Memoryless,DontCare+DontCare>1+0/2#9,R32Float,Memoryless,DontCare+DontCare>1+0'
        traced = row.replace('@0=2000000', scratch+'~6@0=2000000').replace('@0=3000000', '@1=3000000')
        self.assertEqual(costs(traced)['reload_paths'],
                         {'scratch colours discarded': dict(count=1, ms_per_swap=1),
                          'interrupted': dict(count=1, ms_per_swap=1.5)})
        self.assertEqual(metrics.reload_path(scratch+'~2:ds', '0'), 'other scratch colour')
        self.assertEqual(metrics.reload_path(scratch+'~e:d', '0'), 'scratch colours discarded')

    def test_hitch_overlap_excludes_partial_traces_and_merges_intervals(self):
        with TemporaryDirectory() as root:
            sf = Path(root) / 'present.log'
            sf.write_text('input_start 1\nsf: ns=20000000\nsf: ns=80000000\ninput_end 90000000\n')
            lines = [
                'frame: op=swap id=1 swap_ns=10000000 id=2 swap=3 a state=drawn ok',
                'delivery: seq=7 swap=3 sent=14000000',
                'glass: seq=7 swap=3 ns=20000000 lead=1 ready_age=0',
                'frame: op=swap id=1 swap_ns=70000000 id=2 swap=4 a state=drawn ok',
                'delivery: seq=8 swap=4 sent=74000000',
                'glass: seq=8 swap=4 ns=80000000 lead=1 ready_age=0',
            ]
            for start in (5, 15, 65):
                lines.append(f'm2v-passes start={start*1000000} ns=15000000 truncated=false '
                             'recording=1 commit=2 scheduled=3 retiring=85000000 '
                             'R1688x1902/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=9')
            data = Path(root) / 'gpu-host'
            data.write_text('\n'.join(lines))
            marker = Path(root) / 'pass-coverage'
            self.assertEqual(metrics.analyze(sf, data, None, True)['gpu'], {'probe': True})
            marker.write_text('other')
            self.assertEqual(metrics.analyze(sf, data, None, True)['gpu'], {'probe': True})
            marker.write_text('dependencies')
            v = metrics.analyze(sf, data, None, True)
            self.assertEqual(v['gaps_50ms'], {'enqueued': 1})
            self.assertTrue(v['gpu']['probe'])
            overlap = v['gpu']['long_enqueue_overlap']
            # [10,30] and [65,70] cover 25 of the 60 ms between swaps.
            self.assertEqual(overlap['uncovered_ms']['p50'], 35)
            self.assertEqual(overlap['covered_pct']['p50'], 41.667)
            for extra in ('m2v-passes start=? truncated=true',
                          lines[-1].replace('ns=15000000', 'ns=0'),
                          lines[-1].replace('retiring=85000000', 'retiring=70000000')):
                data.write_text('\n'.join(lines + [extra]))
                self.assertNotIn('long_enqueue_overlap', metrics.analyze(sf, data, None, True)['gpu'])

    def test_ambiguous_present_does_not_enter_overlap(self):
        glass = {(1, 1): (10, 0, 0), (2, 2): (80, 0, 0), (3, 3): (80, 0, 0)}
        enqueues = []
        groups = [(120, {(1, 1): 5, (2, 2): 76, (3, 3): 77})]
        result = metrics.long_gaps({10, 80}, glass, groups, {1: 1, 2: 70, 3: 72},
                                   limit=50, enqueues=enqueues)
        self.assertEqual(result, {'unmatched': 1})
        self.assertFalse(enqueues)

    def test_area_bounds(self):
        entry = ' xr10area=1:baseline:0,0,64x64:0,0,64x64:0,0,32x32'
        m = metrics.area_totals([entry])
        self.assertEqual(m['actual_saved_px'], 0)
        self.assertEqual(m['raw_possible_px'], 3072)
        with self.assertRaises(ValueError):
            metrics.area_totals([entry.replace(':0,0,64x64:', ':0,0,8x8:', 1)])

    def test_splits(self):
        for case in ['inner-grids', 'cover-home', 'inner-settings']:
            a = gestures('train', 5, case)
            self.assertEqual(a, gestures('train', 5, case))
            self.assertNotEqual(a, gestures('validation', 5, case))
            self.assertEqual(len(a.split(',')), 12)

    def test_cover_swipes_stay_below_floating_handle(self):
        self.assertEqual(gestures('fixed', 345, 'inner-grids'), '')
        for split in ['fixed', 'train', 'validation']:
            for case in ['cover-home', 'cover-fold', 'cover-app-library']:
                rows = gestures(split, 345, case).split(',')
                self.assertEqual(len(rows), 12)
                for row in rows:
                    self.assertIn(int(row.split('/')[-1]), range(65, 79))

    def test_profiles(self):
        saved = {profiles.KERNEL: b'--p-cores\nSpringBoard\n', profiles.HOST: None}
        self.assertIn(b'--duo-adaptive-queue', profiles.profile('queue', saved)[profiles.KERNEL])
        self.assertIn(b'IDROID_CA_DEMAND_POLICY=1', profiles.profile('ca', saved)[profiles.KERNEL])
        reference = profiles.profile('dependencies', saved)
        for name, option in profiles.TURNIP.items():
            candidate = profiles.profile(name, saved)
            self.assertEqual(reference[profiles.KERNEL], candidate[profiles.KERNEL])
            self.assertEqual(reference[profiles.HOST] + f'--env\n{option}\n'.encode(),
                             candidate[profiles.HOST])
        self.assertIsNone(profiles.profile('clean', saved)[profiles.HOST])
        with self.assertRaises(ValueError):
            profiles.profile('baseline', profiles.profile('queue', saved))
        self.assertEqual(telemetry(['Thermal Status: 0', '   temperature: 341', '  20 40']),
                         dict(thermal=0, battery_c=34.1, kgsl_last_window_pct=50))

    def test_layout_overrides_fps(self):
        row = dict(result='measured', screenshots=[dict(issues=['blank Calendar'])],
                   metrics=dict(window_fps=40))
        faster = copy.deepcopy(row)
        faster['metrics']['window_fps'] = 120
        self.assertIn('layout veto', compare(row, faster)[0])

    def test_deadline_identity_and_epochs(self):
        one = 'duo cadence: display=1 swap=22 submitted=120000 requested=144000'
        two = 'duo cadence: display=0 swap=23 submitted=240000 requested=288000'
        start = {22: 1000000000, 23: 1000000000}
        sent = {22: 1001500000, 23: 1000900000}
        sample = metrics.cadence([one, two], 1, start, sent)
        self.assertEqual(sample['lead_ms']['p50'], 1)
        self.assertEqual(sample['late_before_delivery'], 1)
        self.assertEqual(sample['joined'], 1)
        self.assertEqual(metrics.cadence([one, one], 1, start, sent)['joined'], 0)

    def test_vote_is_not_presentation_and_idle_tail_is_excluded(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'present.log'
            path.write_text('input_start 1\ninput_end 100000001\n'
                            'sf: ns=1000000\nsf: ns=50000000\n')
            gpu = path.with_name('gpu-host')
            gpu.write_text(''.join(f'frame: op=swap id=1 swap_ns={t} id=1 swap={i} a state=drawn ok\n'
                                   for i, t in enumerate([1, 1000000, 100000010], 1)))
            kernel = path.with_name('ikernel')
            kernel.write_text('idroid ca demand reason=drag\n'
                              'idroid ca demand stop periods_60_80_120_other=0:0:20:0\n' +
                              ''.join(f'duo cadence: display=0 swap={i} submitted={t} requested={t+1}\n'
                                      for i, t in enumerate([1, 200001, 5550000], 1)))
            m = metrics.analyze(path, gpu, kernel, False)
            self.assertEqual(m['window_fps'], 20)
            self.assertEqual(m['vote_trace']['completed_periods']['120'], 20)
            self.assertTrue(m['vote_trace']['last_event_stop'])
            self.assertEqual(m['request_intervals'], {'120': 1})

    def test_gap_stages_require_consecutive_identity(self):
        unit = 1000000
        keys = [(9, 15), (10, 16), (11, 17), (12, 18), (13, 20)]
        swaps = {k[1]: t*unit for k,t in zip(keys, [1, 15, 24, 33, 50])}
        sent = {k: t*unit for k,t in zip(keys, [7, 20, 35, 44, 60])}
        glass = {k: (t*unit, 0, 0) for k,t in zip(keys, [10, 26, 42, 58, 74])}
        sf = {v[0] for v in glass.values()} | {90*unit}
        self.assertEqual(metrics.long_gaps(sf, glass, [(120, sent)], swaps),
                         dict(enqueued=1, sent=1, presentation=1, nonconsecutive=1, unmatched=1))
