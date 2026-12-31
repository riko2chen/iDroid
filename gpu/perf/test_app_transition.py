# SPDX-License-Identifier: GPL-3.0-or-later

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("app-transition.py").resolve()

FIXTURE = """@@ layer iDroid panel#42
@@ phase open
@@ quiet
16666667
1 100000000 90000000
@@ baseline
16666667
1 100000000 90000000
1 110000000 90000000
@@ sample
8333333
1 110000000 90000000
1 200000000 195000000
1 222000000 207000000
1 210000000 207000000
1 9223372036854775807 300000000
0 600000000 500000000
@@ sample
8333333
1 200000000 195000000
1 210000000 207000000
1 230000000 227000000
1 230000000 229000000
@@ settled
16666667
1 210000000 207000000
1 230000000 227000000
1 230000000 229000000
1 330000000 229000000
@@ finished
"""


class AppTransitionTest(unittest.TestCase):
    def analyze(self, capture):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture"
            path.write_text(capture)
            return subprocess.run([str(SCRIPT), "--analyze", str(path)], capture_output=True,
                                  text=True, timeout=5)

    def test_unique_frames_and_no_baseline_to_first_gap(self):
        result = self.analyze(FIXTURE + FIXTURE.replace("phase open", "phase exit"))
        self.assertEqual(result.returncode, 0, result.stderr)
        for phase in ("open", "exit"):
            self.assertIn(f"{phase}: 3 unique presented frames across 30.00 ms (66.67 FPS)", result.stdout)
        self.assertIn("p50=15.00 ms p95=20.00 ms max=20.00 ms", result.stdout)
        self.assertIn("First-frame latency unavailable", result.stdout)

    def test_unsettled_sample(self):
        result = self.analyze(FIXTURE.replace("330000000 229000000", "330000000 329000000"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("still changing at the end", result.stdout)

    def test_input_clock_excludes_prior_frames_reported_late(self):
        capture = FIXTURE.replace(
            "@@ sample\n8333333\n1 110000000 90000000",
            "@@ input_ns 190000000\n@@ sample\n8333333\n1 110000000 90000000\n"
            "1 180000000 175000000\n1 205000000 185000000",
        )
        result = self.analyze(capture)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("late prior frames filtered: 2", result.stdout)
        self.assertIn("input command to first fresh present: 10.00 ms", result.stdout)
        self.assertIn("3 unique presented frames across 30.00 ms", result.stdout)

    def test_input_clock_must_share_surfaceflinger_clock(self):
        result = self.analyze(FIXTURE.replace("@@ sample", "@@ input_ns 100000000\n@@ sample", 1))
        self.assertEqual(result.returncode, 1)
        self.assertIn("input clock precedes the baseline presentation", result.stdout)

    def test_already_animating(self):
        result = self.analyze(FIXTURE.replace("110000000 90000000\n@@ sample", "110000000 109000000\n@@ sample"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("already changing before input", result.stdout)

    def test_rolling_history_loss(self):
        result = self.analyze(FIXTURE.replace(
            "1 200000000 195000000\n1 210000000 207000000\n1 230000000",
            "1 230000000",
        ))
        self.assertEqual(result.returncode, 1)
        self.assertIn("history rolled over", result.stdout)

    def fake_device(self, focus, coordinates, *options, lose_focus=False, clock=False, animated=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tools = {
                "adb": 'test "$1 $2" = "shell -T" || exit 42; shift 2; exec "$@"',
                "dumpsys": """
case "$1 $2" in
  "window ") if test -f lost; then cat lost; else echo "$FOCUS"; fi ;;
  "SurfaceFlinger --list") echo 'RequestedLayerState{iDroid panel#42 parentId=1}' ;;
  "SurfaceFlinger --latency")
    test "$3" = "iDroid panel#42" || exit 41
    printf '8333333\\n1 100000000 90000000\\n'
    if test "$ANIMATED" = 1; then
        echo tick >> ticks
        if test "$(wc -l < ticks)" -ge 2; then echo '1 130000000 120000000'; fi
        if test "$(wc -l < ticks)" -ge 6; then echo '1 220000000 219000000'; fi
    fi
    if test -f inputs; then printf '1 200000000 190000000\\n1 210000000 209000000\\n'; fi
    if test -f inputs && test "$(wc -l < inputs)" -eq 2; then
        printf '1 300000000 290000000\\n1 310000000 309000000\\n'
    fi
    ;;
esac""",
                "input": """
echo "$*" >> inputs
if test "$LOSE_FOCUS" = 1; then echo 'mCurrentFocus=com.android.launcher/.Home' > lost; fi""",
                "wm": 'echo "Physical size: 1080x1920"',
                "sleep": "exec /bin/sleep 0.12",
                "monotonic-ns": "if test -f inputs; then echo 250000000; else echo 150000000; fi",
            }
            for name, body in tools.items():
                command = root / name
                command.write_text("#!/bin/sh\n" + body + "\n")
                command.chmod(0o755)
            env = dict(os.environ, FOCUS=focus, LOSE_FOCUS=str(int(lose_focus)),
                       ANIMATED=str(int(animated)), PATH=directory + os.pathsep + os.environ["PATH"])
            clock_option = ["--clock", str(root / "monotonic-ns")] if clock else []
            result = subprocess.run([str(SCRIPT), *coordinates, "--window-ms", "200", *clock_option, *options],
                                    cwd=root, capture_output=True, env=env, text=True, timeout=10)
            inputs = (root / "inputs").read_text().splitlines() if (root / "inputs").exists() else []
            return result, inputs

    def test_one_tap_waits_for_pre_input_quiet_and_retains_late_present(self):
        result, inputs = self.fake_device("mCurrentFocus=Window{abc u0 dev.idroid.panel/.MainActivity}",
                                          ["222", "617"], "--open-only", "--quiet-retries", "3",
                                          animated=True, clock=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(inputs, ["tap 222 617"])
        self.assertIn("3 unique presented frames", result.stdout)

    def test_capture_sends_only_the_requested_inputs(self):
        result, inputs = self.fake_device("mCurrentFocus=Window{abc u0 dev.idroid.panel/.MainActivity}",
                                          ["222", "617"], "--exit-swipe", "100", "1910", "100", "700", "50")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(inputs, ["tap 222 617", "swipe 100 1910 100 700 50"])

    def test_capture_samples_clock_before_each_input(self):
        result, inputs = self.fake_device("mCurrentFocus=Window{abc u0 dev.idroid.panel/.MainActivity}",
                                          ["222", "617"], clock=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(result.stdout.count("input command to first fresh present: 50.00 ms"), 2)
        self.assertEqual(inputs, ["tap 222 617", "keyevent KEYCODE_BACK"])

    def test_foreground_guard_before_touch(self):
        result, inputs = self.fake_device("mCurrentFocus=com.android.launcher/.Home", ["222", "617"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("MainActivity is not in front", result.stderr)
        self.assertEqual(inputs, [])

    def test_foreground_loss_prevents_exit_input(self):
        result, inputs = self.fake_device("mCurrentFocus=Window{abc u0 dev.idroid.panel/.MainActivity}",
                                          ["222", "617"], lose_focus=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(inputs, ["tap 222 617"])


if __name__ == "__main__":
    unittest.main()
