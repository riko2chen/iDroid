// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

namespace lab {
struct Box { uint32_t l, t, r, b; };
struct ClipPlane {
  uint32_t w, h, n, axes;
  Box boxes[32];
  uint32_t x[2048], y[2048];
};
static_assert(sizeof(ClipPlane) == 16 + 32*16 + 4096*4);
constexpr size_t clipBytes = sizeof(ClipPlane) + 1688*1902*sizeof(uint32_t);

// Each axis changes membership only at the two half-open edges. Preserve
// duplicate draws in different bits. Empty rectangles cancel by XOR.
inline void project(ClipPlane& p) {
  std::fill_n(p.x, p.w + 1, 0);
  std::fill_n(p.y, p.h + 1, 0);
  for (unsigned i = 0; i < p.n; ++i) {
    const auto [l,t,r,b] = p.boxes[i];
    const auto bit = 1u << i;
    p.x[l] ^= bit;
    p.x[r] ^= bit;
    p.y[t] ^= bit;
    p.y[b] ^= bit;
  }
  for (unsigned x = 1; x < p.w; ++x) p.x[x] ^= p.x[x - 1];
  for (unsigned y = 1; y < p.h; ++y) p.y[y] ^= p.y[y - 1];
}

// Consecutive equal masks are one band. The Cartesian product has at
// most (2*32+1)^2 cells. Only the verifier expands the table to pixels.
struct Bands {
  uint8_t index[2048];
  unsigned first[65];

  unsigned compact(uint32_t* masks, unsigned count) {
    unsigned used = 0;
    for (unsigned i = 0; i < count; ++i) {
      if (!used || masks[used-1] != masks[i]) {
        if (used == 65) throw std::runtime_error("too many clip edges");
        first[used] = i;
        masks[used++] = masks[i];
      }
      index[i] = uint8_t(used-1);
    }
    return used;
  }
};

// Independent row painter. Reuse rows only up to the next vertical edge.
inline void paint(const ClipPlane& p, std::vector<uint32_t>& out) {
  for (unsigned y = 0; y < p.h;) {
    auto row = out.begin() + p.w*y;
    std::fill_n(row, p.w, 0);
    unsigned next = p.h;
    for (unsigned i = 0; i < p.n; ++i) {
      const auto [l,t,r,b] = p.boxes[i];
      if (y < t) next = std::min(next, t);
      if (y < b) next = std::min(next, b);
      if (y >= t && y < b)
        for (unsigned x = l; x < r; ++x) row[x] |= 1u << i;
    }
    while (++y < next) std::copy_n(row, p.w, out.begin() + p.w*y);
  }
}

template<class Dispatch>
void compareClips(void* mapped, Dispatch dispatch, const char* path) {
  std::ifstream in(path, std::ios::binary);
  auto word = [&]() {
    uint32_t value;
    if (!in.read(reinterpret_cast<char*>(&value), 4)) throw std::runtime_error("truncated clip input");
    return value;
  };
  const auto magic = word(), passes = word(), axes = word();
  if (magic != 0x31504c43 || !passes || passes > 128 || axes > 2)
    throw std::runtime_error("bad clip input");
  auto& gpu = *new (mapped) ClipPlane{};
  auto pixels = reinterpret_cast<uint32_t*>(static_cast<char*>(mapped) + sizeof(ClipPlane));
  for (unsigned pass = 0; pass < passes; ++pass) {
    ClipPlane p{};
    p.w = word();
    p.h = word();
    p.axes = axes;
    unsigned count = word();
    if (!((p.w == 1688 && p.h == 1902) || (p.w == 780 && p.h == 1828)) ||
        !count || count > 256) throw std::runtime_error("bad clip geometry");
    std::vector<uint32_t> oracle(p.w*p.h);
    uint64_t gpuNs = 0, planNs = 0, cells = 0;
    for (unsigned first = 0; first < count; first += 32) {
      p.n = std::min(32u, count - first);
      for (unsigned i = 0; i < p.n; ++i) {
        Box b{word(),word(),word(),word()};
        if (b.r < b.l || b.b < b.t || b.r > p.w || b.b > p.h)
          throw std::runtime_error("bad clip bounds");
        p.boxes[i] = b;
      }
      paint(p, oracle);
      Bands xBand, yBand;
      auto begin = std::chrono::steady_clock::now();
      if (axes) project(p);
      unsigned w = p.w, h = p.h;
      if (axes == 2) {
        w = xBand.compact(p.x, p.w);
        h = yBand.compact(p.y, p.h);
      }
      gpu = p;
      gpu.w = w;
      gpu.h = h;
      planNs += std::chrono::duration_cast<std::chrono::nanoseconds>(
          std::chrono::steady_clock::now()-begin).count();
      cells += w*h;
      if (axes == 2) {
        for (unsigned y = 0; y < h; ++y)
          for (unsigned x = 0; x < w; ++x)
            pixels[y*w+x] = ~oracle[yBand.first[y]*p.w + xBand.first[x]];
      } else {
        std::transform(oracle.begin(), oracle.end(), pixels, [](uint32_t x) { return ~x; });
      }
      gpuNs += dispatch(((w + 15)/16)*((h + 7)/8));
      bool ok = true;
      if (axes == 2) {
        std::vector<uint32_t> table(pixels, pixels+w*h);
        for (unsigned y = 0; y < p.h; ++y)
          for (unsigned x = 0; x < p.w; ++x)
            ok &= oracle[y*p.w+x] == table[yBand.index[y]*w + xBand.index[x]];
      } else {
        ok = std::equal(oracle.begin(), oracle.end(), pixels);
      }
      if (!ok)
        throw std::runtime_error("scissor membership mismatch at pass " + std::to_string(pass) +
                                 " plane " + std::to_string(first/32));
    }
    std::cout << "clips " << pass << ' ' << axes << ' ' << count << ' '
              << p.w*p.h << ' ' << planNs << ' ' << gpuNs << ' ' << cells << '\n';
  }
  if (in.peek() != EOF) throw std::runtime_error("trailing clip input");
}
} // namespace lab
