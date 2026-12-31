// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "scene.h"
#include <functional>

namespace lab {
// Bounded, little-endian local recording for the arm64 test fixture alone.
using Image = std::vector<uint8_t>;
using Header = std::array<uint32_t, 5>;
inline Header header(unsigned seed) { return {0x31414351, width, height, 48, seed}; }
using Record = std::array<uint32_t, 2>;
constexpr uint32_t rejectedFrame = UINT32_MAX;

using Visit = std::function<void(int, Stack, bool, const Image&)>;
void quartz_fixture(unsigned seed, const Visit& visit);
void compare_ca(Scene&, const std::function<uint64_t(unsigned)>&, unsigned, const char*);
}  // namespace lab
