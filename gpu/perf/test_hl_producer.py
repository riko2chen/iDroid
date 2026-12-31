# SPDX-License-Identifier: GPL-3.0-or-later
import struct
import unittest

from ca_lab.tasks import HEADER
from hl_producer import (Coverage, analyze, guest_encoder_metrics, parse_buffers,
                         swipe_commands, swipe_overlap, swipe_presentations)


def pass_row(recording, commit, scheduled, start, duration, retiring, *, canvas=True):
    def ns(time):
        return '?' if time is None else str(time * 1_000_000)

    size = '1688x1902' if canvas else '100x200'
    return (f'm2v-passes start={ns(start)} ns={ns(duration)} truncated=false '
            f'recording={ns(recording)} commit={ns(commit)} scheduled={ns(scheduled)} retiring={ns(retiring)} '
            f'R{size}/0#1,RGB10A82PXR10,Private,Clear+Store>1+0@0=1000')


def frame(swap, enqueue, finish, shown):
    first = (enqueue + 1) * 1_000_000
    stages = ','.join(str(t) for t in [first] * 6 + [finish * 1_000_000])
    return [f'frame: op=swap surface=10 swap_ns={enqueue * 1_000_000} '
            f'wait=1:20 release=1:21 swap={swap} seq=32 state=drawn result=0x5 ns={stages}',
            f'delivery: seq={swap + 10} swap={swap} sent={first}',
            f'glass: seq={swap + 10} swap={swap} ns={shown * 1_000_000} lead=100 ready_age=100']


def guest_pass(serial, cb, begin, draw, end, size=(1688, 1902), *, v2=False):
    events = struct.pack('<2Q', 4, end * 1_000_000)
    if draw is not None:
        events = struct.pack('<5Q', 4102 | (3 << 16), draw * 1_000_000, 3, 0, 6) + events
    auxiliary = struct.pack('<9Q', 42, *([0] * 8)) if v2 else b''
    version = 0x324b5341544143 if v2 else 0x314b5341544143
    return HEADER.pack(version, (HEADER.size + len(auxiliary) + len(events)) // 8,
                       serial, begin * 1_000_000, cb, 1, *size, 80, 1, 2, 1, 0, 0, 0, 0,
                       0.0, 0.0, 0.0, 1.0) + auxiliary + events


class ProducerTest(unittest.TestCase):
    def test_span_union_clips_and_merges(self):
        spans = Coverage([(8, 10), (1, 3), (2, 4), (4, 5), (12, 12), (2, 3)])
        self.assertEqual(list(spans.inside(3, 9)), [(3, 5), (8, 9)])
        self.assertEqual(spans.elapsed(3, 9), 3)
        self.assertEqual(spans.longest_gap(3, 9), 3)
        self.assertEqual(spans.longest_gap(6, 13), 3)
        self.assertEqual(spans.elapsed(5, 8), 0)

    def test_trace_preserves_cpu_marks_for_unknown_gpu_and_split_work(self):
        rows = [pass_row(1, 2, 5, 4, 2, 8).replace('truncated=false', 'truncated=true'),
                pass_row(1, 2, 3, None, None, 8, canvas=False),
                pass_row(1, 2, 3, 5, 4, 8),
                pass_row(2, 1, 3, 5, 2, 8), 'm2v-passes incomplete']
        records, counts = parse_buffers(rows, '1688x1902')
        self.assertEqual(counts, dict(lines=5, dependencies=0, truncated=1, start_before_scheduled=1,
                                      missing_gpu=1, invalid_gpu=1, invalid_cpu=1, malformed=1))
        self.assertEqual([b.canvas for b in records], [True, False, True])
        self.assertIn(('gpu_span', 4_000_000, 6_000_000), list(records[0].spans()))
        self.assertNotIn('scheduled_to_start', dict((k, (a, b)) for k, a, b in records[0].spans()))
        for b in records[1:]:
            self.assertEqual([k for k, _, _ in b.spans()],
                             ['recording_to_commit', 'commit_to_scheduled', 'recording_to_retiring'])

    def test_swipe_boundaries_describe_commands(self):
        pairs = swipe_commands(['swipe_begin 5', 'swipe_end 20', 'swipe_begin 25', 'swipe_end 35'], 1, 40)
        result, within = swipe_overlap([(5, 20), (20, 25), (10, 25), (25, 40)], pairs, 1)
        self.assertEqual(within, [(5, 20)])
        self.assertEqual(result['counts'], {'within_one_command': 1, 'outside_commands': 1,
                                            'crosses_command_boundary': 2})
        with self.assertRaisesRegex(ValueError, 'alternating'):
            swipe_commands(['swipe_begin 5', 'swipe_end 20', 'swipe_begin 25'], 1, 40)

    def test_strict_swipe_rate_counts_empty_commands_and_excludes_idle_gaps(self):
        lines = ['input_start 1', 'input_end 500000000', '0.0 continuous_snapshots 3',
                 'swipe_begin 10000000', 'swipe_end 110000000',
                 'swipe_begin 200000000', 'swipe_end 300000000',
                 'swipe_begin 350000000', 'swipe_end 450000000',
                 'sf: ns=60000000', 'sf: ns=10000000', 'sf: ns=110000000',
                 'sf: ns=170000000', 'sf: ns=360000000']
        stats = swipe_presentations(lines)
        self.assertEqual(stats['frames'], [2, 0, 1])
        self.assertEqual(stats['fps'], 10)
        self.assertEqual(stats['low1'], 20)
        self.assertEqual(stats['gaps_ge_50ms'], 1)
        self.assertEqual(stats['gap_ms']['n'], 1)
        self.assertEqual(stats['first_ms']['n'], 2)
        with self.assertRaisesRegex(ValueError, 'continuous'):
            swipe_presentations(lines[:2] + lines[3:])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            swipe_presentations(lines + lines[-1:])

    def test_joined_hitch_overlaps_follow_the_host_clock(self):
        host = frame(2, 160, 170, 168) + frame(1, 100, 110, 108) + frame(3, 170, 176, 176)
        host += [pass_row(121, 122, 123, 131, 9, 141, canvas=False),
                 pass_row(96, 102, 104, 116, 9, 130)]
        kernel = ['duo cadence: display=1 swap=1 submitted=24000 requested=192000',
                  'duo cadence: display=1 swap=2 submitted=1464000 requested=1632000']
        present = ['input_start 90000000', 'input_end 180000000',
                   'swipe_begin 95000000', 'swipe_end 165000000',
                   'sf: ns=176000000', 'sf: ns=108000000', 'sf: ns=168000000']
        guest = (guest_pass(1, 9, 1, None, 2) + guest_pass(2, 10, 58, 59, 60) +
                 guest_pass(3, 11, 65, 66, 67))
        result = analyze(host, kernel, present, 'inner', coverage='dependencies', guest_tasks=guest)
        self.assertEqual(result['long_presentation_gap_stages'], {'enqueued': 1})
        short = result['windows']['short_consecutive_drawn']['all_buffers']
        self.assertEqual(short['enqueue_gap_ms']['p50'], 10)
        long = result['windows']['matched_long_enqueue']
        self.assertEqual(long['anchors']['guest_submit_gap_ms']['p50'], 60)
        self.assertEqual(long['anchors']['guest_requested_gap_ms']['p50'], 60)
        self.assertEqual(long['anchors']['after_previous_host_finish_ms']['p50'], 50)
        stages = long['all_buffers']['span_coverage_ms']
        self.assertEqual(stages['recording_to_retiring']['p50'], 41)
        self.assertEqual(stages['gpu_span']['p50'], 18)
        self.assertEqual(stages['recording_to_commit']['p50'], 3)
        self.assertEqual(stages['commit_to_scheduled']['p50'], 3)
        self.assertEqual(stages['scheduled_to_start']['p50'], 20)
        self.assertEqual(long['all_buffers']['scheduled_to_start_during_recorded_gpu_ms']['p50'], 2)
        self.assertEqual(long['all_buffers']['scheduled_to_start_outside_recorded_gpu_ms']['p50'], 18)
        self.assertEqual(long['all_buffers']['no_recorded_lifetime_ms']['p50'], 19)
        self.assertEqual(long['all_buffers']['longest_no_recorded_lifetime_ms']['p50'], 19)
        self.assertEqual(long['canvas_buffers']['no_recorded_lifetime_ms']['p50'], 30)
        self.assertEqual(long['canvas_buffers']['event_counts']['recording']['p50'], 0)
        swipes = result['swipe_commands']['long_intervals']
        self.assertEqual(swipes['long_presentation']['counts'], {'crosses_command_boundary': 1})
        self.assertEqual(swipes['matched_long_enqueue']['counts'], {'within_one_command': 1})
        bracket = result['guest_encoder']['within_swipe_matched_enqueue_guest_brackets']
        self.assertEqual(bracket['counts'], {'measured': 1})
        self.assertEqual(bracket['pairs'][0]['next_swap'], 2)
        self.assertEqual(bracket['pairs'][0]['next_guest_submit_ns'], 61_000_000)
        self.assertEqual(bracket['pairs'][0]['next_android_enqueue_ns'], 160_000_000)
        self.assertEqual(bracket['pairs'][0]['last_pass_guest_end_ns'], 60_000_000)
        self.assertEqual(bracket['timing']['last_end_to_next_submit_ms']['p50'], 1)

    def test_all_swipes_includes_short_pairs_and_excludes_crossings(self):
        host = sum((frame(i, t, t+9, t+8) for i, t in enumerate((100, 112, 124, 136), 1)), [])
        kernel = [f'duo cadence: display=1 swap={i} submitted={t*24000} requested={t*24000}'
                  for i, t in enumerate((1, 13, 25, 37), 1)]
        guest = b''.join(guest_pass(i, i+9, t, t+1, t+2)
                         for i, t in enumerate((1, 9, 21, 33, 39), 1))
        present = ['input_start 90000000', 'input_end 150000000',
                   'swipe_begin 95000000', 'swipe_end 116000000',
                   'swipe_begin 120000000', 'swipe_end 147000000']
        result = analyze(host, kernel, present, 'inner', guest_tasks=guest, all_swipes=True)
        cohort = result['guest_encoder']['within_swipe_consecutive_guest_brackets']
        self.assertEqual(cohort['counts'], {'measured': 2})
        self.assertEqual([(p['previous_swap'], p['next_swap']) for p in cohort['pairs']],
                         [(1, 2), (3, 4)])
        self.assertEqual(cohort['pairs'][1]['next_android_enqueue_ns'], 136000000)
        with self.assertRaisesRegex(ValueError, 'swipe command markers'):
            analyze(host, kernel, present[:2], 'inner', guest_tasks=guest, all_swipes=True)

    def test_duplicate_swap_is_ambiguous_and_empty_trace_stays_empty(self):
        host = frame(1, 100, 110, 108) + frame(2, 160, 169, 168)
        present = ['input_start 90000000', 'input_end 180000000', 'sf: ns=108000000', 'sf: ns=168000000']
        result = analyze(host, [], present, 'inner')
        self.assertEqual(result['long_presentation_gap_stages'], {'enqueued': 1})
        self.assertNotIn('no_recorded_lifetime_ms', result['windows']['matched_long_enqueue']['all_buffers'])
        result = analyze(host + [host[0]], [], present, 'inner')
        self.assertEqual(result['long_presentation_gap_stages'], {'unmatched': 1})
        self.assertEqual(result['windows']['matched_long_enqueue']['all_buffers']['intervals'], 0)

    def test_guest_encoder_uses_only_continuous_serial_runs(self):
        data = (guest_pass(2, 9, 6, 8, 10) + guest_pass(1, 9, 1, 3, 5) +
                guest_pass(3, 10, 70, 75, 78) + guest_pass(5, 11, 500, 501, 502) +
                guest_pass(6, 12, 503, None, 504) + guest_pass(7, 13, 490, 491, 492))
        result = guest_encoder_metrics(data, '1688x1902', 50)
        self.assertEqual(result['continuous_serial_runs'], 3)
        self.assertEqual(result['missing_serials_between_records'], 1)
        self.assertEqual(result['serial_time_reversals'], 1)
        self.assertEqual(result['unique_observed_cb_ids'], 5)
        self.assertEqual(result['contiguous_cb_groups'], 5)
        self.assertEqual(result['overlapping_adjacent_passes'], 0)
        self.assertEqual(result['adjacent_pass_gaps_at_least_long_ms'], dict(same_cb=0, changed_cb=1))
        self.assertEqual(result['adjacent_pass_end_to_begin_ms']['changed_cb']['max'], 60)
        self.assertEqual(result['adjacent_pass_end_to_begin_ms']['same_cb']['max'], 1)
        self.assertEqual(result['first_observed_after_cb_change']['passes'], 2)
        self.assertEqual(result['first_observed_after_cb_change']['begin_to_first_draw_ms']['max'], 5)
        self.assertEqual(result['all_recorded_passes']['begin_to_end_ms']['max'], 8)
        self.assertEqual(result['all_recorded_passes']['passes_with_recognized_draw'], 5)

    def test_guest_encoder_rejects_corrupt_or_wrong_panel_recording(self):
        data = guest_pass(1, 1, 1, 2, 3, size=(780, 1828))
        with self.assertRaisesRegex(ValueError, 'wrong canvas'):
            guest_encoder_metrics(data, '1688x1902', 50)
        with self.assertRaisesRegex(ValueError, 'invalid task header'):
            guest_encoder_metrics(data[:-1], '780x1828', 50)

    def test_guest_brackets_bound_measures_and_exclusions(self):
        data = b''.join(guest_pass(serial, serial, begin, begin, end, v2=True)
                        for serial, begin, end in [(1, 1, 3), (2, 65, 66), (3, 72, 74), (4, 81, 83),
                                                   (6, 101, 103), (7, 150, 153), (8, 200, 203)])
        # One millisecond is 24,000 guest ticks. Requested timestamps are not used.
        cadence = {key: [(int(ms * 24_000), 0)] for key, ms in
                   [(1, 10), (2, 80), (8, 76), (9, 102), (10, 65.5), (11, 80), (12, 87), (13, 244),
                    (14, 10), (15, 80), (18, 75), (19, 80), (20, 90), (21, 80)]}
        cadence[14].append(cadence[14][0])
        pairs = [(1, 2), (8, 9), (10, 11), (12, 13), (14, 15), (16, 17), (18, 19), (20, 21)]
        result = guest_encoder_metrics(data, '1688x1902', 50, brackets=pairs, cadence=cadence)
        self.assertEqual(result['file_limit_bytes'], 32 * 1024 * 1024)
        bracket = result['within_swipe_matched_enqueue_guest_brackets']
        self.assertEqual(bracket['candidates'], len(pairs))
        self.assertEqual(bracket['counts'], dict(measured=1, serial_discontinuity_or_ambiguity=1,
                                               pass_crosses_guest_anchor=1, outside_guest_capture=1,
                                               ambiguous_guest_anchor=1, missing_guest_anchor=1,
                                               no_observed_pass_in_continuous_bracket=1,
                                               nonmonotonic_guest_anchors=1))
        valid = bracket['pairs'][0]
        self.assertEqual(valid['prior_submit_to_first_begin_ms'], 55)
        self.assertEqual(valid['first_begin_to_last_end_ms'], 9)
        self.assertEqual(valid['last_end_to_next_submit_ms'], 6)
        self.assertEqual(valid['recorded_pass_union_ms'], 3)
        self.assertEqual(valid['first_pass_guest_begin_ns'], 65_000_000)
        self.assertEqual(valid['observed_encoder_guest_tids'], [42])


if __name__ == '__main__':
    unittest.main()
