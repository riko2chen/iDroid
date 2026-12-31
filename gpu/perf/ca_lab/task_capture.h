// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
// Force-included only in an instrumented build of our Metal driver.
#include <stddef.h>
#include <stdint.h>

void caObserveOp(const void*, uint16_t, const void*, size_t);
#define RGFX_OBSERVE_OP caObserveOp
#ifdef __OBJC__
@class MTLRenderPassDescriptor;
void caObservePass(const void*, uint64_t, MTLRenderPassDescriptor*, bool);
#define RGFX_OBSERVE_PASS caObservePass
#else
// Keep the C++ class definition identical in every translation unit.
#define RGFX_OBSERVE_PASS 1
#endif

#ifdef __cplusplus
struct CaScope {
    uint64_t kind, object, begin;
    CaScope(uint64_t, uint64_t);
    ~CaScope();
};
#define RGFX_OBSERVE_SCOPE(kind, object) CaScope caScope(kind, object)
#endif
