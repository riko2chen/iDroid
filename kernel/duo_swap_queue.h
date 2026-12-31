// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>

namespace idroid {

// One ordered swap worker. Measure how long it holds that worker, including the
// producer wait and host copy, without mixing in time behind older swaps.
class DuoSwapQueue {
 public:
  static constexpr uint64_t kPeriod = 1000000000ull / 120;
  static constexpr uint64_t kMaxWait = 2 * kPeriod;

  uint64_t enqueue(int display, uint64_t now) {
    if (display != display_ || now - queued_at_ >= 6 * kPeriod) reset();
    display_ = display;
    queued_at_ = now;
    return generation_;
  }

  void reset() {
    if (display_ == -1) return;
    ++generation_;
    display_ = -1;
    queued_at_ = started_at_ = service_ns_ = 0;
    slow_ = 0;
    congested_ = false;
  }

  void start(uint64_t generation, uint64_t now) {
    if (current(generation)) started_at_ = now;
  }

  void complete(uint64_t generation, uint64_t now, bool copied) {
    if (!current(generation) || !started_at_) return;
    const auto elapsed = now - started_at_;
    started_at_ = 0;
    if (!copied || elapsed > 6 * kPeriod) {
      // The host can recover after an unconfirmed or blocked copy. Require
      // fresh samples before tightening the producer again.
      reset();
      return;
    }
    const auto sample = std::min(elapsed, 3 * kPeriod);
    service_ns_ = service_ns_ ? (3 * service_ns_ + sample) / 4 : sample;
    slow_ = ((slow_ << 1) | unsigned(elapsed > kPeriod)) & 0x3fu;
    const int misses = std::popcount(slow_);
    congested_ = misses >= (congested_ ? 3 : 4);
  }

  bool current(uint64_t generation) const { return display_ >= 0 && generation_ == generation; }
  uint64_t service_ns() const { return service_ns_; }

  // Number of queued swaps allowed when SwapEnd returns. One swap can
  // independently be in the worker. Only ask the producer to wait until this
  // swap reaches the worker if queued work threatens its requested beat.
  size_t pending_limit(uint64_t now, uint64_t requested, size_t older) const {
    if (!congested_ || !started_at_ || !requested ||
        (requested < now && now - requested > kMaxWait) ||
        (requested > now && requested - now > 4 * kPeriod))
      return 1;
    const uint64_t active_age = now - started_at_;
    const uint64_t residual = service_ns_ > active_age ? service_ns_ - active_age : 0;
    const uint64_t work = residual + (1 + std::min<size_t>(older, 3)) * service_ns_;
    return requested <= now || work > requested - now ? 0 : 1;
  }

 private:
  uint64_t generation_ = 1;
  uint64_t queued_at_ = 0, started_at_ = 0, service_ns_ = 0;
  int display_ = -1;
  unsigned slow_ = 0;
  bool congested_ = false;
};

}  // namespace idroid
