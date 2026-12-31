// SPDX-License-Identifier: GPL-3.0-or-later
// Offline sensitivity analysis. There is no simulation of pixels or SurfaceFlinger FPS.
#include "hl_policy.h"

#include <chrono>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using namespace hl;
struct Buffer {
  Feedback f;
  Ns clear, reload;
};
struct Event {
  Ns when;
  size_t id;
  bool retired;
};
struct Trace {
  std::string name;
  int inner;
  Ns lo, hi, swaps, window;
  std::vector<Buffer> rows;
  std::vector<Event> events;
};

void require(bool ok) {
  if (!ok) throw std::runtime_error("invalid or incomplete HLGPU1 data");
}

std::vector<Trace> read(std::istream& in) {
  std::string version;
  in >> version;
  require(version == "HLGPU1");
  std::vector<Trace> traces;
  for (Trace t; in >> t.name; t = {}) {
    size_t n;
    in >> t.inner >> t.lo >> t.hi >> t.swaps >> t.window >> n;
    require(in && t.lo > 0 && t.hi > t.lo && t.swaps > 0 && t.window >= t.hi-t.lo &&
            (t.inner == 0 || t.inner == 1) && n && n < 10'000'000);
    Ns previous = 0;
    for (size_t i = 0; i < n; ++i) {
      Buffer b{};
      auto& f = b.f;
      in >> f.start >> f.job.scheduled >> f.duration >> f.retired >> f.job.clear >> f.job.reload
         >> b.clear >> b.reload;
      require(in && f.start >= previous && f.job.scheduled > 0 && f.job.scheduled <= f.start &&
              f.duration > 0 && f.retired >= f.start && f.retired-f.start >= f.duration &&
              b.clear >= 0 && b.reload >= 0 && b.clear <= f.duration-b.reload &&
              f.retired < (1LL << 60));
      previous = f.start + f.duration;
      t.events.push_back({f.job.scheduled, i, false});
      t.events.push_back({f.retired, i, true});
      t.rows.push_back(b);
    }
    // Submissions see only retirements strictly earlier than their timestamp.
    std::stable_sort(t.events.begin(), t.events.end(), [](Event a, Event b) {
      return a.when == b.when ? a.retired < b.retired : a.when < b.when;
    });
    // Execution order must never break ties between two simultaneous
    // submissions. Such traces need an independent enqueue sequence number.
    for (size_t i = 1; i < t.events.size(); ++i) {
      auto a = t.events[i-1], b = t.events[i];
      require(a.when != b.when || a.retired || b.retired);
    }
    traces.push_back(std::move(t));
  }
  require(!traces.empty() && in.eof());
  return traces;
}

struct Score {
  std::vector<Ns> waits;
  Ns work_error = 0;
  size_t late = 0, missed = 0, false_alarms = 0;
  uint64_t checksum() const {
    return std::accumulate(waits.begin(), waits.end(), uint64_t(work_error)) +
           late + missed * 3 + false_alarms * 7;
  }
  void add(Estimate e, Feedback f) {
    const auto wait = f.start - f.job.scheduled;
    waits.push_back(std::abs(e.wait - wait));
    work_error += std::abs(e.work - f.duration);
    // A fixed per-command horizon, not a CA deadline.
    const bool actual = wait + f.duration > beat;
    const bool predicted = e.wait + e.work > beat;
    late += actual;
    missed += actual && !predicted;
    false_alarms += !actual && predicted;
  }
};

template<class Policy>
Score evaluate(const Trace& t) {
  Policy policy;
  Score score;
  for (auto event : t.events) {
    const Feedback f = t.rows[event.id].f;
    if (event.retired) {
      policy.complete(f);
    } else {
      const Estimate prediction = policy.submit(f.job);
      if (f.job.canvas() && f.job.scheduled >= t.lo && f.job.scheduled < t.hi)
        score.add(prediction, f);
    }
  }
  require(!score.waits.empty());
  return score;
}

// A counterfactual holds observed GPU issue order, scheduled times, and
// non-service gaps fixed. Only subtract known, disjoint stage time. A zero-cost
// stage is an impossible upper bound on removable work, never a rendering mode.
struct Sensitivity {
  Ns busy = 0, waits = 0, count = 0;
};
Sensitivity perturb(const Trace& t, bool clear, bool reload) {
  Sensitivity s;
  Ns old_end = 0, new_end = 0;
  for (const auto& b : t.rows) {
    const auto& f = b.f;
    const Ns gap = f.start - std::max(old_end, f.job.scheduled);
    const Ns start = std::max(new_end, f.job.scheduled) + gap;
    const Ns removed = (clear ? b.clear : 0) + (reload ? b.reload : 0);
    new_end = start + f.duration - removed;
    old_end = f.start + f.duration;
    require(start >= f.job.scheduled && start <= f.start && new_end <= old_end);
    if (!clear && !reload) require(start == f.start);
    // Same work cohort even when its simulated end moves across a boundary.
    const Ns clipped = std::max<Ns>(0, std::min(t.hi, old_end) - std::max(t.lo, f.start));
    s.busy += clipped - (clipped == f.duration ? removed : 0);
    if (f.job.canvas() && f.job.scheduled >= t.lo && f.job.scheduled < t.hi) {
      s.waits += start - f.job.scheduled;
      ++s.count;
    }
  }
  return s;
}

void emit(const Trace& t, const char* name, Score s) {
  std::sort(s.waits.begin(), s.waits.end());
  const size_t n = s.waits.size();
  auto percentile = [&](double p) { return s.waits[size_t(std::ceil(p*n))-1] / 1e6; };
  std::cout << t.name << ',' << name << ',' << n << ',' << percentile(.50) << ',' << percentile(.95)
            << ',' << s.work_error / (1e6*n) << ',' << s.late << ',' << s.missed << ',' << s.false_alarms;
  for (int mask : {0, 2, 1, 3}) {
    auto s = perturb(t, mask & 1, mask & 2);
    std::cout << ',' << s.busy/(1e6*t.swaps) << ',' << s.waits/(1e6*s.count);
  }
  std::cout << '\n';
}
}  // namespace

int main(int argc, char** argv) try {
  if (argc < 2 || argc > 3) throw std::runtime_error("usage: hl-replay trace.gpu [iterations]");
  std::ifstream file(argv[1]);
  auto traces = read(file);
  int iterations = argc == 3 ? std::stoi(argv[2]) : 1;
  require(iterations > 0 && iterations <= 100000);
  std::cout << std::fixed << std::setprecision(3)
            << "case,policy,n,wait_abs_p50_ms,wait_abs_p95_ms,work_mae_ms,over_budget,false_negative,false_positive"
               ",busy_ms,mean_wait_ms,no_reload_ms,no_reload_wait_ms,no_clear_ms,no_clear_wait_ms,no_xr_ms,no_xr_wait_ms\n";
  Ns recorded = 0;
  for (auto& t : traces) {
    recorded += t.window;
    emit(t, "history", evaluate<History>(t));
    emit(t, "work", evaluate<WorkQueue>(t));
    emit(t, "outstanding", evaluate<Outstanding>(t));
  }
  // Include all candidate evaluations and sensitivity passes, exclude I/O and reporting.
  auto begin = std::chrono::steady_clock::now();
  uint64_t check = 0;
  for (int loop = 0; loop < iterations; ++loop) {
    for (auto& t : traces) {
      check += evaluate<History>(t).checksum() + evaluate<WorkQueue>(t).checksum();
      check += evaluate<Outstanding>(t).checksum();
      for (int m = 0; m < 4; ++m) {
        auto s = perturb(t, m&1, m&2);
        check += s.waits + s.busy;
      }
    }
  }
  auto elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now()-begin).count();
  std::cerr << "recorded_s=" << recorded/1e9 << " iterations=" << iterations
            << " wall_s=" << elapsed << " replay_ms=" << elapsed*1000/iterations
            << " checksum=" << check << '\n';
} catch (const std::exception& e) {
  std::cerr << e.what() << '\n';
  return 1;
}
