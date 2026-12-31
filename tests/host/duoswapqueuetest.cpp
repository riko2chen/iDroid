// SPDX-License-Identifier: GPL-3.0-or-later

#include <cstdio>

#include "../../kernel/duo_swap_queue.h"

using idroid::DuoSwapQueue;
constexpr uint64_t P = DuoSwapQueue::kPeriod;

int failures;

void check(bool ok, const char* reason) {
  if (ok) return;
  ++failures;
  std::fprintf(stderr, "FAIL %s\n", reason);
}

struct Stream {
  DuoSwapQueue queue;
  uint64_t now = 100 * P;

  void sample(uint64_t elapsed, bool copied = true) {
    auto generation = queue.enqueue(1, now);
    queue.start(generation, now);
    now += elapsed;
    queue.complete(generation, now, copied);
  }

  size_t limit(uint64_t ahead, size_t older = 0) {
    auto generation = queue.enqueue(1, now);
    auto probe = queue;
    probe.start(generation, now);
    const auto at = now + probe.service_ns() * 3 / 4;
    return probe.tail_budget(at, at + ahead, older) ? 0 : 1;
  }
};

int main() {
  Stream s;
  check(s.limit(P / 2) == 1, "cold-start default");
  for (int i = 0; i < 12; ++i) s.sample(P / 2);
  s.sample(4 * P);
  check(s.limit(P / 2) == 1, "one stalled copy cannot tighten pressure");
  for (int i = 0; i < 6; ++i) s.sample(P / 2);
  for (int i = 0; i < 3; ++i) s.sample(3 * P / 2);
  check(s.limit(P / 2) == 1, "reserve a run of four slow samples");
  s.sample(3 * P / 2);
  check(s.limit(P / 2) == 0, "sustained work threatens the next beat");
  check(s.limit(4 * P) == 1 && s.limit(P / 2, 1) == 1,
        "preserve overlap with a distant deadline or older pending work");
  check(s.limit(5 * P) == 1, "far future target uses baseline");
  check(s.queue.tail_budget(s.now, s.now + P, 0) == 0, "idle worker uses baseline");
  const auto active = s.queue.enqueue(1, s.now);
  s.queue.start(active, s.now);
  const auto tail = s.now + s.queue.service_ns() * 3 / 4;
  check(!s.queue.tail_budget(tail, 0, 0) && !s.queue.tail_budget(tail, tail - 3 * P, 0),
        "missing and stale targets use baseline");
  check(s.queue.tail_budget(tail, tail - P / 2, 0) == s.queue.service_ns() - (tail - s.now),
        "only wait for the remaining tail of a copy");
  check(!s.queue.tail_budget(s.now + P / 4, s.now + P, 0), "never wait on a fresh copy");
  check(!s.queue.tail_budget(s.now + 2 * P, s.now + 2 * P, 0), "late worker preserves overlap");

  for (int i = 0; i < 4; ++i) s.sample(P / 2);
  check(s.limit(P / 2) == 1, "light copies restore baseline during motion");
  for (int i = 0; i < 4; ++i) s.sample(3 * P / 2);
  check(s.limit(P / 2) == 0, "a new overloaded burst tightens again");
  s.now += 6 * P;
  check(s.limit(P / 2) == 1 && s.queue.service_ns() == 0, "idle expires state");

  for (int i = 0; i < 4; ++i) s.sample(3 * P / 2);
  s.sample(P, false);
  check(s.limit(P / 2) == 1 && s.queue.service_ns() == 0, "failed copy invalidates state");
  for (int i = 0; i < 4; ++i) s.sample(3 * P / 2);
  s.sample(7 * P);
  check(s.limit(P / 2) == 1 && s.queue.service_ns() == 0, "an anomalous stall invalidates state");

  for (int i = 0; i < 4; ++i) s.sample(3 * P / 2);
  const auto inner = s.queue.enqueue(1, s.now);
  s.queue.start(inner, s.now);
  const auto cover = s.queue.enqueue(0, s.now + P / 4);
  s.queue.start(cover, s.now + P / 4);
  s.queue.complete(inner, s.now + P, true);
  check(!s.queue.current(inner) && s.queue.current(cover) && s.queue.service_ns() == 0,
        "display change invalidates old completions");
  s.queue.complete(cover, s.now + 3 * P / 4, true);
  check(s.queue.service_ns() == P / 2, "only the new display's copy is measured");
  s.queue.reset();
  check(!s.queue.current(cover) && s.queue.service_ns() == 0, "explicit fallback invalidates pending work");
  if (!failures) std::puts("done");
  return failures != 0;
}
