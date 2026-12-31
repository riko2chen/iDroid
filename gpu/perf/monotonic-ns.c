// SPDX-License-Identifier: GPL-3.0-or-later
// Device-side command timestamp for app-transition.py --clock.
#include <stdio.h>
#include <time.h>

int main(void) {
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now)) return 1;
  printf("%lld\n", (long long)now.tv_sec * 1000000000LL + now.tv_nsec);
  return 0;
}
