// SPDX-License-Identifier: GPL-3.0-or-later
// A private model tree, never an app's presentation tree. Reference pixels come
// from QuartzCore, independently of our layer reader and the Vulkan program.
#import <QuartzCore/QuartzCore.h>
#include "scene.h"
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <functional>
#include <fstream>
#include <cstdio>
#include <iostream>
#include <random>
#include <stdexcept>

namespace {
using namespace lab;

// Only for the flat tree built below. Its root is transparent, the context has
// unit scale, and every color is created in the context's sRGB space. Restrict
// the channels to endpoints so 8-bit coverage maps exactly to 510 XR steps.
bool snapshot(CALayer* root, CGColorSpaceRef space, Stack& layers) {
  for (CALayer* l in root.sublayers) {
    if (l.class != CALayer.class || l.contents || l.sublayers.count || l.mask ||
        l.delegate || l.animationKeys.count || l.filters.count || l.backgroundFilters.count ||
        l.compositingFilter || l.cornerRadius || l.borderWidth || l.shadowOpacity ||
        l.hidden || l.opacity != 1 || l.zPosition || !CATransform3DIsIdentity(l.transform) ||
        !l.backgroundColor || !CFEqual(CGColorGetColorSpace(l.backgroundColor), space) ||
        CGColorGetNumberOfComponents(l.backgroundColor) != 4) return false;
    const CGRect r = l.frame;
    const double edges[] = {CGRectGetMinX(r), CGRectGetMinY(r), CGRectGetMaxX(r), CGRectGetMaxY(r)};
    for (double x : edges)
      if (!std::isfinite(x) || x != std::floor(x) || std::abs(x) > 65536) return false;
    const CGFloat* c = CGColorGetComponents(l.backgroundColor);
    int a = std::lround(c[3]*255);
    if (std::abs(c[3]*255-a) > 0.0001) return false;
    Pixel src = {0,0,0,a};
    for (int i = 0; i < 3; ++i) {
      if (c[i] != 0 && c[i] != 1) return false;
      if (c[i] == 1) src[i] = 2*a;
    }
    layers.push_back({int(edges[0]),int(edges[1]),int(edges[2]),int(edges[3]),src});
  }
  return true;
}

#ifndef LAB_GUEST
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
#endif

// Bounded, little-endian local recording for the arm64 test fixture alone.
using Image = std::vector<uint8_t>;
using Header = std::array<uint32_t, 5>;
Header header(unsigned seed) { return {0x31414351, width, height, 48, seed}; }
using Record = std::array<uint32_t, 2>;
constexpr uint32_t rejectedFrame = UINT32_MAX;

template<class Visit>
void fixture(unsigned seed, Visit visit) {
  @autoreleasepool {
    std::vector<uint8_t> rgba(width*height*4);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(rgba.data(), width, height, 8, width*4,
        space, kCGImageAlphaPremultipliedLast | (uint32_t)kCGBitmapByteOrder32Big);
    if (!ctx) throw std::runtime_error("cannot create sRGB context");
    // Align the bitmap row order with logical layer coordinates.
    CGContextTranslateCTM(ctx, 0, height);
    CGContextScaleCTM(ctx, 1, -1);
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    CALayer* root = [CALayer layer];
    root.frame = CGRectMake(0,0,width,height);
    auto rect = [&](CGRect r, CGFloat red, CGFloat green, CGFloat blue, CGFloat alpha) {
      CALayer* l = [CALayer layer];
      l.frame = r;
      const CGFloat components[] = {red, green, blue, alpha};
      CGColorRef color = CGColorCreate(space, components);
      l.backgroundColor = color;
      CGColorRelease(color);
      [root addSublayer:l];
      return l;
    };
    CALayer* behind = rect(CGRectMake(64,80,35,47), 0,1,0,1);
    CALayer* card = rect(CGRectMake(30,41,210,150), 0,0,1,1);
    CALayer* badge = rect(CGRectMake(0,0,83,91), 1,0,0,128./255.);
    std::mt19937 rng(seed);
    for (int i = 0; i < 48; ++i) {
      // Exercise hidden updates, removal/reinsertion, clipping, unsupported
      // effects, a fractional translation, and a generation change.
      behind.position = CGPointMake(95.5 + rng()%80, 100.5 + rng()%50);
      if (i%8 == 2) [card removeFromSuperlayer];
      if (i%8 == 3) [root insertSublayer:card below:badge];
      if (i%8 >= 2) badge.position = CGPointMake(int(rng()%(width+60))-30, rng()%height);
      card.cornerRadius = i%8 == 4 ? 13 : 0;
      if (i%8 == 6) badge.position = CGPointMake(10.25, 40.25);
      else badge.frame = CGRectMake(floor(badge.frame.origin.x), floor(badge.frame.origin.y), 83,91);
      CGContextClearRect(ctx, root.bounds);
      [root renderInContext:ctx];
      CGContextFlush(ctx);
      Stack current;
      const bool supported = snapshot(root, space, current);
      visit(i, std::move(current), supported, rgba);
    }
    [CATransaction commit];
    CGContextRelease(ctx);
    CGColorSpaceRelease(space);
  }
}
}  // namespace

#ifdef LAB_GUEST
// No display, daemon or global compositor hooks. Write only this process's tree.
int main(int argc, char** argv) try {
  if (argc != 3) return 2;
  const unsigned seed = std::stoul(argv[1]);
  std::ofstream out(argv[2], std::ios::binary);
  out.exceptions(std::ios::badbit | std::ios::failbit);
  auto put = [&](const auto& value) {
    out.write(reinterpret_cast<const char*>(&value), sizeof(value));
  };
  put(header(seed));
  fixture(seed, [&](int i, const Stack& current, bool supported, const Image& pixels) {
    put(Record{uint32_t(i), supported ? uint32_t(current.size()) : rejectedFrame});
    if (!supported) return;
    for (const auto& layer : current) put(layer);
    out.write(reinterpret_cast<const char*>(pixels.data()), pixels.size());
  });
  out.close();
  puts("ca-lab guest complete");
  return 0;
} catch (const std::exception& e) {
  std::fprintf(stderr, "ca-lab: %s\n", e.what());
  return 1;
}
#else
void compare_ca(lab::Scene& s, const std::function<void(unsigned)>& run, unsigned seed,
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
    if (n) run(n);
    auto end = Clock::now();
    // Host times, ns. The synchronous run includes queue submission and
    // completion. Exclude file I/O, counters and the independent oracle.
    if (timing) {
      using Ns = std::chrono::nanoseconds;
      std::cout << "timing " << seed << " " << i << " " << valid << " " << n << " "
                << std::chrono::duration_cast<Ns>(planned-start).count() << " "
                << std::chrono::duration_cast<Ns>(end-submit).count() << '\n';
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
    fixture(seed, consume);
  }
  if (checked != 36 || rejected != 12) throw std::runtime_error("unexpected fixture coverage");
  std::cout << (path ? "Duo guest" : "QuartzCore") << " seed=" << seed
            << " checked=" << checked << " fallback=" << rejected
            << " full=" << full << " verified_pixels=" << checked*width*height
            << " initial_layer_tiles=" << initialVisits << " update_layer_tiles=" << updateVisits
            << " initial_fills=" << initialFills << " update_fills=" << updateFills
            << " dispatched_tiles=" << tiles << " full_tiles=" << checked*cols*rows << '\n';
}
#endif
