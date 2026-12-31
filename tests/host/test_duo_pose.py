# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the kernel report and both orderings of a Duo handoff on the host."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / 'kernel/iokit.cpp').read_text()


def fragment(start, stop):
    first = SOURCE.index(start)
    return SOURCE[first:SOURCE.index(stop, first)]


class DuoPose(unittest.TestCase):
    def test_handoff(self):
        program = """
#include <atomic>
#include <cassert>
#include <cstdint>
struct Display { std::atomic<int> hinged; } display, *g_displays = &display;
int events;
uint8_t state[8];
""" + fragment('uint8_t g_state_hinge,', 'void send_device_state(') + """
void send_device_state(uint64_t) {
""" + fragment('  const uint8_t o = g_state_orientation;', '  memcpy(q.report, report,') + """
  for (int i = 0; i < 8; ++i) state[i] = report[i];
  ++events;
}
""" + fragment('void device_state_from_hinge(', '// How far the hinge is open, in degrees') + """
void check(int device, int cover, int book, int hinge) {
  assert(state[1] == device && state[2] == cover && state[3] == book);
  assert(state[4] == hinge && display.hinged == (hinge != 1));
}
int main() {
  device_state_from_hinge(180, 2, 1, 0);
  check(1, 1, 3, 3);
  device_state_from_orientation(3, 0);
  check(3, 1, 3, 3);
  device_state_from_orientation(1, 0);
  check(1, 1, 3, 3);
  device_state_from_hinge(0, 1, 1, 0);
  check(1, 1, 3, 1);
  device_state_from_hinge(90, 2, 1, 0);
  check(1, 1, 3, 2);
  device_state_from_hinge(180, 2, 1, 0);
  check(1, 1, 3, 3);
  device_state_from_orientation(3, 0);
  check(3, 1, 3, 3);
  int count = events;
  device_state_from_orientation(5, 0);
  device_state_from_hinge(180, 2, 1, 0);
  assert(events == count);
  device_state_from_hinge(180, 2, 2, 0);
  check(3, 3, 2, 3);
  device_state_from_hinge(180, 2, 3, 0);
  check(3, 2, 4, 3);
  device_state_from_hinge(180, 2, 4, 0);
  check(3, 4, 1, 3);
  device_state_from_hinge(180, 2, 0, 0);
  check(3, 3, 3, 3);
  device_state_from_orientation(4, 0);
  check(4, 4, 4, 3);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'pose'
            subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-x', 'c++',
                            '-', '-o', exe], input=program, text=True, check=True)
            subprocess.run([exe], check=True)


if __name__ == '__main__':
    unittest.main()
