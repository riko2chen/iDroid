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

  // Extra backpressure may only occupy the predicted tail of an active
  // copy. Waiting for a whole new copy serializes the producer with the
  // worker. Leave the normal one-pending policy intact whenever there
  // are older pending swaps or the current copy has overrun the model.
  uint64_t tail_budget(uint64_t now, uint64_t requested, size_t older) const {
    if (!congested_ || older || !started_at_ || now <= started_at_ || !requested ||
        (requested < now && now - requested > kMaxWait) ||
        (requested > now && requested - now > 4 * kPeriod))
      return 0;
    const uint64_t age = now - started_at_;
    if (age >= service_ns_) return 0;
    const uint64_t residual = service_ns_ - age;
    if (residual > kPeriod || residual > age) return 0;
    if (requested > now && residual + service_ns_ <= requested - now) return 0;
    return residual;
  }

 private:
  uint64_t generation_ = 1;
  uint64_t queued_at_ = 0, started_at_ = 0, service_ns_ = 0;
  int display_ = -1;
  unsigned slow_ = 0;
  bool congested_ = false;
};

}  // namespace idroid
