// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <cstdint>
#include <cstring>
#ifdef __aarch64__
#include <arm_neon.h>
#endif

namespace idroid::hostlink {

// BGR10_XR is already in the sRGB curve. 384..894 maps to 0..255,
// i.e. a saturated subtraction and a rounded right shift by one.
// The hash only compares consecutive frames within one client session.
inline void scan_xr(const uint8_t* src, uint8_t* dst, uint32_t width,
                    uint64_t& h0, uint64_t& h1, uint64_t& h2, uint64_t& h3) {
  constexpr uint64_t prime = 0x100000001b3ull;
#ifdef __aarch64__
  auto channel = [](uint32x4_t a, uint32x4_t b) {
    auto values = vandq_u16(vcombine_u16(vmovn_u32(a), vmovn_u32(b)), vdupq_n_u16(1023));
    return vqrshrn_n_u16(vqsubq_u16(values, vdupq_n_u16(384)), 1);
  };
  for (; width >= 8; width -= 8, src += 32, dst += 32) {
    auto a = vreinterpretq_u32_u8(vld1q_u8(src));
    auto b = vreinterpretq_u32_u8(vld1q_u8(src + 16));
    uint8x8x4_t rgba = {{channel(vshrq_n_u32(a, 20), vshrq_n_u32(b, 20)),
                        channel(vshrq_n_u32(a, 10), vshrq_n_u32(b, 10)),
                        channel(a, b), vdup_n_u8(255)}};
    vst4_u8(dst, rgba);
    h0 = (h0 ^ vgetq_lane_u64(vreinterpretq_u64_u32(a), 0)) * prime;
    h1 = (h1 ^ vgetq_lane_u64(vreinterpretq_u64_u32(a), 1)) * prime;
    h2 = (h2 ^ vgetq_lane_u64(vreinterpretq_u64_u32(b), 0)) * prime;
    h3 = (h3 ^ vgetq_lane_u64(vreinterpretq_u64_u32(b), 1)) * prime;
  }
#endif
  for (; width; --width, src += 4, dst += 4) {
    uint32_t px;
    memcpy(&px, src, 4);
    for (int c = 0; c < 3; ++c) {
      unsigned v = (px >> (20 - 10 * c)) & 1023;
      dst[c] = v <= 384 ? 0 : v >= 894 ? 255 : (v - 383) / 2;
    }
    dst[3] = 255;
    h0 = (h0 ^ px) * prime;
  }
}
}  // namespace idroid::hostlink
