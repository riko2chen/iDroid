// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <vector>

namespace lab {
constexpr int width = 509, height = 457, tile = 8;
constexpr int cols = (width + tile - 1) / tile, rows = (height + tile - 1) / tile;
using Pixel = std::array<int32_t, 4>;
struct Layer {
  int32_t x, y, right, bottom;
  Pixel src;
  bool operator==(const Layer&) const = default;
};
struct Tile { uint32_t x, y, mask, unused; };
struct alignas(16) Scene {
  Layer layers[32];
  Tile tiles[4096];
  uint32_t rgb[262144], alpha[262144];
};
static_assert(sizeof(Layer) == 32 && sizeof(Tile) == 16 && cols*rows <= 4096);
using Stack = std::vector<Layer>;

// An ordinal is part of the layer identity. Mark both old and new extents,
// including disappeared layers. A fully covering, opaque source overwrites
// both planes. No previous color or alpha is needed inside a dirty tile.
inline int plan(Scene& s, const Stack& old, const Stack& now, bool valid, bool supported) {
  if (!supported || now.size() > 32 || old.size() > 32) return -1;
  for (auto& l : now) {
    if (l.x > l.right || l.y > l.bottom || l.src[3] < 0 || l.src[3] > 255) return -1;
    for (int c = 0; c < 3; ++c) if (l.src[c] < -384 || l.src[c] > 638) return -1;
  }
  bool dirty[cols*rows]{};
  uint32_t masks[cols*rows]{};
  auto bin = [&](const Layer& l, uint32_t bit, bool change) {
    const int x0 = std::clamp(l.x, 0, width), x1 = std::clamp(l.right, 0, width);
    const int y0 = std::clamp(l.y, 0, height), y1 = std::clamp(l.bottom, 0, height);
    if (x0 >= x1 || y0 >= y1) return;
    for (int y = y0/tile; y <= (y1-1)/tile; ++y) {
      for (int x = x0/tile; x <= (x1-1)/tile; ++x) {
        const int at = y*cols+x;
        // Scan in painter order. Only a *current* solid can hide earlier
        // writes. Its own change must survive even when its old box moved.
        // Clip the last tile to the actual surface, including the 1px edge.
        if (bit && l.src[3] == 255 && x0 <= x*tile && y0 <= y*tile &&
            x1 >= std::min((x+1)*tile, width) && y1 >= std::min((y+1)*tile, height)) {
          dirty[at] = change;
          masks[at] = bit;
        } else {
          dirty[at] |= change;
          masks[at] |= bit;
        }
      }
    }
  };
  for (size_t i = 0; i < std::max(old.size(), now.size()); ++i) {
    bool change = i >= old.size() || i >= now.size() || !(old[i] == now[i]);
    if (change && i < old.size()) bin(old[i], 0, true);
    if (i < now.size()) {
      s.layers[i] = now[i];
      bin(now[i], 1u << i, change);
    }
  }
  int n = 0;
  for (unsigned i = 0; i < cols*rows; ++i) {
    if (!valid || dirty[i])
      s.tiles[n++] = {(i%cols)*tile, (i/cols)*tile, masks[i], 0};
  }
  return n;
}
}  // namespace lab
