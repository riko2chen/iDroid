// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace hl {
using Ns = std::int64_t;
constexpr Ns beat = 1'000'000'000 / 120;

// Everything visible to a candidate before the GPU executes this buffer.
// Deliberately no trace identifier, actual order, duration or future timestamps.
struct Job {
  Ns scheduled;
  unsigned clear, reload;
  bool canvas() const { return clear || reload; }
};
struct Estimate {
  Ns wait, work;
};
struct Feedback {
  Job job;
  Ns start, duration, retired;
};

inline void learn(Ns& value, Ns sample) {
  value = value ? (3 * value + sample) / 4 : sample;
}

// Historical delay ignores work the GPU has not yet finished.
class History {
 public:
  Estimate submit(Job job) const { return {wait_, work_[job.canvas()]}; }
  void complete(Feedback f) {
    if (f.job.canvas()) learn(wait_, f.start - f.job.scheduled);
    learn(work_[f.job.canvas()], f.duration);
  }

 private:
  Ns wait_ = 0;
  Ns work_[2]{};
};

// Group by attachment actions. Predict the tail from work in flight, including
// competing non-canvas commands. Completed samples only, reset at each episode.
class WorkQueue {
 public:
  Estimate submit(Job job) {
    const Ns cost = cost_[bucket(job)];
    const Ns start = pending_ ? std::max(job.scheduled, tail_) : job.scheduled;
    tail_ = start + cost;
    ++pending_;
    return {start - job.scheduled, cost};
  }
  void complete(Feedback f) {
    learn(cost_[bucket(f.job)], f.duration);
    --pending_;
  }

  static unsigned bucket(Job j) { return unsigned(j.clear > 0) * 4 + std::min(j.reload, 3u); }
 private:
  std::array<Ns, 8> cost_{};
  Ns tail_ = 0;
  unsigned pending_ = 0;
};

// Re-anchor at observed GPU completions. An outstanding command still counts
// even if the previous prediction would have retired it already. A late CPU
// callback cannot move the GPU clock backwards.
class Outstanding {
 public:
  Estimate submit(Job job) {
    Ns tail = anchor_;
    for (size_t i = 0; i < count_.size(); ++i)
      tail += count_[i] * (cost_[i] + gap_);
    unsigned k = WorkQueue::bucket(job);
    if (!pending_++) anchor_ = job.scheduled;
    ++count_[k];
    return {std::max<Ns>(0, tail - job.scheduled) + gap_, cost_[k]};
  }
  void complete(Feedback f) {
    auto k = WorkQueue::bucket(f.job);
    --count_[k];
    --pending_;
    learn(cost_[k], f.duration);
    if (f.start >= anchor_) learn(gap_, f.start - std::max(anchor_, f.job.scheduled));
    anchor_ = std::max(anchor_, f.start + f.duration);
  }

 private:
  std::array<unsigned, 8> count_{};
  std::array<Ns, 8> cost_{};
  unsigned pending_ = 0;
  Ns gap_ = 0, anchor_ = 0;
};
}  // namespace hl
