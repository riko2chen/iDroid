// SPDX-License-Identifier: GPL-3.0-or-later
// Check the same bounded guest recording on desktop or Android Vulkan.
#include "recording.h"
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <utility>

namespace lab {
namespace {
void verify_ca(const Scene& s, const std::vector<uint8_t>& rgba, int frame) {
  for (int i = 0; i < width*height; ++i) {
    const uint8_t* p = &rgba[4*i];
    uint32_t rgb = ((384u + 2*p[0]) << 20) | ((384u + 2*p[1]) << 10) | (384u + 2*p[2]);
    if (rgb != s.rgb[i] || p[3] != s.alpha[i])
      throw std::runtime_error("QuartzCore mismatch frame=" + std::to_string(frame) +
          " x=" + std::to_string(i%width) + " y=" + std::to_string(i/width) +
          " expected=" + std::to_string(rgb) + "/" + std::to_string(p[3]) +
          " actual=" + std::to_string(s.rgb[i]) + "/" + std::to_string(s.alpha[i]));
  }
}
}  // namespace

void compare_ca(lab::Scene& s, const std::function<uint64_t(unsigned)>& run, unsigned seed,
                const char* path) {
  const bool timing = std::getenv("IDROID_CA_TIMING") != nullptr;
  Stack previous;
  bool valid = false;
  int checked = 0, rejected = 0, tiles = 0, full = 0;
  int initialVisits = 0, updateVisits = 0, initialFills = 0, updateFills = 0;
  auto consume = [&](int i, Stack current, bool supported, const Image& rgba) {
    if (supported != (i%8 != 4 && i%8 != 6))
      throw std::runtime_error("unexpected layer admission at " + std::to_string(i));
    if (i%16 == 0) valid = false;
    using Clock = std::chrono::steady_clock;
    auto start = Clock::now();
    int n = plan(s, previous, current, valid, supported);
    auto planned = Clock::now();
    if (n < 0) {
      ++rejected;
      valid = false;
      previous.clear();
      return;
    }
    if (!valid && n != cols*rows) throw std::runtime_error("stale tiles after fallback");
    for (int j = 0; j < n; ++j) {
      (valid ? updateVisits : initialVisits) += std::popcount(s.tiles[j].mask());
      (valid ? updateFills : initialFills) += s.tiles[j].rgbPlusOne != 0;
    }
    auto submit = Clock::now();
    uint64_t gpu = n ? run(n) : 0;
    auto end = Clock::now();
    // Host times, ns. The synchronous run includes queue submission and
    // completion. Exclude file I/O, counters and the independent oracle.
    if (timing) {
      using Ns = std::chrono::nanoseconds;
      std::cout << "timing " << seed << " " << i << " " << valid << " " << n << " "
                << std::chrono::duration_cast<Ns>(planned-start).count() << " "
                << std::chrono::duration_cast<Ns>(end-submit).count();
      if (gpu) std::cout << " " << gpu;
      std::cout << '\n';
    }
    verify_ca(s, rgba, i);
    full += !valid;
    valid = true;
    tiles += n;
    previous = std::move(current);
    ++checked;
  };
  if (path) {
    std::ifstream in(path, std::ios::binary);
    in.exceptions(std::ios::badbit | std::ios::failbit);
    auto get = [&](auto& value) {
      in.read(reinterpret_cast<char*>(&value), sizeof(value));
    };
    Header h;
    get(h);
    if (h != header(seed)) throw std::runtime_error("unexpected capture format or seed");
    Image pixels(width*height*4);
    for (unsigned i = 0; i < h[3]; ++i) {
      Record r;
      get(r);
      bool supported = r[1] != rejectedFrame;
      if (r[0] != i || (supported && r[1] > 32))
        throw std::runtime_error("missing frame or invalid layer count");
      Stack current(supported ? r[1] : 0);
      for (auto& layer : current) get(layer);
      if (supported) in.read(reinterpret_cast<char*>(pixels.data()), pixels.size());
      consume(i, std::move(current), supported, pixels);
    }
    if (in.peek() != EOF) throw std::runtime_error("unexpected trailing frame");
  } else {
#ifdef LAB_QUARTZCORE
    quartz_fixture(seed, consume);
#else
    throw std::runtime_error("recording required");
#endif
  }
  if (checked != 36 || rejected != 12) throw std::runtime_error("unexpected fixture coverage");
  std::cout << (path ? "Duo guest" : "QuartzCore") << " seed=" << seed
            << " checked=" << checked << " fallback=" << rejected
            << " full=" << full << " verified_pixels=" << checked*width*height
            << " initial_layer_tiles=" << initialVisits << " update_layer_tiles=" << updateVisits
            << " initial_fills=" << initialFills << " update_fills=" << updateFills
            << " dispatched_tiles=" << tiles << " full_tiles=" << checked*cols*rows << '\n';
}
}  // namespace lab
