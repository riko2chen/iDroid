// SPDX-License-Identifier: GPL-3.0-or-later
// Diagnostic build only. Observe the descriptor before beginRenderPass
// and allow-listed wire operations before append, without changing them.
#import <Metal/Metal.h>
#import "RgfxResource.h"
#include "task_capture.h"
#include "reims_graphics_wire.h"

#include <atomic>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <sys/stat.h>
#include <time.h>
#include <pthread.h>
#include <sched.h>
#include <unistd.h>

namespace {
using Word = uint64_t;
constexpr Word magic = 0x324b5341544143; // CATASK2, little endian
constexpr size_t limit = 8192;
constexpr off_t maxFile = 32 * 1024 * 1024;
struct Trace {
    const void* encoder;
    size_t used;
    Word data[limit];
    const char* path;
};
thread_local Trace trace{};
std::atomic<Word> serial{0};

bool enabled() {
    static bool on = !strcmp(getprogname(), "backboardd") && getenv("IDROID_CA_TASKS") &&
                     !strcmp(getenv("IDROID_CA_TASKS"), "1");
    return on;
}

Word threadId() {
    uint64_t id = 0;
    pthread_threadid_np(nullptr, &id);
    return id;
}

void append(const char* path, const Word* data, size_t bytes) {
    // Never create or truncate a file in the guest. One append per complete
    // pass. An interrupted or partial write invalidates the recording.
    int fd = open(path, O_WRONLY | O_APPEND | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return;
    struct stat st;
    static std::atomic_flag writing = ATOMIC_FLAG_INIT;
    while (writing.test_and_set(std::memory_order_acquire)) sched_yield();
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
        st.st_size >= 0 && st.st_size <= maxFile - off_t(bytes)) {
        (void)write(fd, data, bytes);
    }
    writing.clear(std::memory_order_release);
    close(fd);
}
} // namespace

void caObservePass(const void* encoder, Word cb, MTLRenderPassDescriptor* desc, bool parallel) {
    if (!enabled()) return;
    auto& t = trace;
    t.encoder = nullptr;
    auto a = desc.colorAttachments[0];
    auto target = a.texture;
    auto w = target.width, h = target.height;
    if (w == 1688 && h == 1902) t.path = "/private/var/tmp/idroid-ca-inner.bin";
    else if (w == 780 && h == 1828) t.path = "/private/var/tmp/idroid-ca-cover.bin";
    else return;
    if (access(t.path, F_OK)) return;
    Word flags = parallel | (!!desc.depthAttachment.texture << 1) |
                 (!!desc.stencilAttachment.texture << 2) | (!!a.resolveTexture << 3);
    for (unsigned i = 1; i < 8; ++i)
        if (desc.colorAttachments[i].texture) flags |= Word(1) << (8 + i);
    auto clear = a.clearColor;
    Word header[] = {magic, 0, ++serial, clock_gettime_nsec_np(CLOCK_UPTIME_RAW),
                     cb, RgfxResourceId(target), w, h, target.pixelFormat,
                     target.sampleCount, a.loadAction, a.storeAction, flags,
                     a.level, a.slice, a.depthPlane, 0, 0, 0, 0};
    static_assert(sizeof clear == 4 * sizeof(Word));
    memcpy(header + 16, &clear, sizeof clear);
    memcpy(t.data, header, sizeof header);
    t.used = sizeof header / sizeof(Word);
    t.data[t.used++] = threadId();
    for (unsigned i = 1; i <= 2; ++i) {
        auto aux = desc.colorAttachments[i];
        auto texture = aux.texture;
        t.data[t.used++] = texture ? RgfxResourceId(texture) : 0;
        t.data[t.used++] = texture.pixelFormat;
        t.data[t.used++] = aux.loadAction;
        t.data[t.used++] = aux.storeAction;
    }
    t.encoder = encoder;
}

void caObserveOp(const void* encoder, uint16_t tag, const void* body, size_t bytes) {
    auto& t = trace;
    if (t.encoder != encoder) return;
    // Only integral resource names, offsets, primitive and raster state.
    // Array ops, unknown state and extension payloads retain just their tag.
    if (((tag < RGFX_OP_RENDER_SET_RENDER_PIPELINE_STATE ||
          tag > RGFX_OP_RENDER_DRAW_INDEXED_PRIMITIVES_INDIRECT) &&
         tag != RGFX_OP_RENDER_SET_VERTEX_BUFFER_OFFSET &&
         tag != RGFX_OP_RENDER_SET_FRAGMENT_BUFFER_OFFSET) ||
        bytes > 64 || bytes % sizeof(Word)) bytes = 0;
    const size_t words = bytes / sizeof(Word);
    if (t.used + 2 + words > limit) {
        t.encoder = nullptr;
        return;
    }
    t.data[t.used++] = tag | Word(words) << 16;
    t.data[t.used++] = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    if (bytes) memcpy(t.data + t.used, body, bytes);
    t.used += words;
    if (tag == RGFX_OP_ENCODER_END) {
        t.encoder = nullptr;
        t.data[1] = t.used;
        append(t.path, t.data, t.used * sizeof(Word));
    }
}

CaScope::CaScope(uint64_t op, uint64_t id)
    : kind(op), object(id), begin(enabled() ? clock_gettime_nsec_np(CLOCK_UPTIME_RAW) : 0) {}

CaScope::~CaScope() {
    if (!begin) return;
    Word end = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    // Separate file so phase timing never depends on the size of the task log.
    Word row[] = {kind, object, begin, end, threadId()};
    append("/private/var/tmp/idroid-ca-cpu.bin", row, sizeof row);
}
