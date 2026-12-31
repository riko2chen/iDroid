<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Duo Core Animation compositor feasibility

Keep Apple's Core Animation transaction server and display scheduler. The first viable experiment is a read-only observation of the scene that `backboardd` has resolved for a display and target time, before Metal rasterization. It could support an alternative renderer for a positively identified subset of frames. The hook for that scene on the Duo firmware still needs to be established and a general replacement compositor is unproven. Specializing a Metal pass is independently testable and can reduce rendering work while Core Animation continues to build its own render plan.

This study used committed source at `0abbabc6` on `vivo-duo` and existing local diagnostic recordings. No guest binary was extracted or inspected for this study. No capture hook or renderer was deployed.

## Where the data crosses

| Boundary | Evidence and limitations |
| --- | --- |
| Client apps and `SpringBoard` → render server | There is evidence for both Mach IPC and shared memory. `mach_msg` in [`kernel/ipc.cpp`](../../kernel/ipc.cpp) resolves per-task port names to shared port IDs and generations, copies inline bytes, out-of-line data and rights, and enqueues ordinary messages. The send-once deallocation path explicitly documents Core Animation's commit synchronization. [`kernel/memobj.cpp`](../../kernel/memobj.cpp) documents Core Animation's `VM_SHARE` buffers. [`kernel/region_notes.h`](../../kernel/region_notes.h) documents the render server querying the regions for image data in incoming transactions. These observations establish transport mechanisms. The endpoint, private payload schema, render graph layout and order in which each producer contributes to the Duo display need live observation. |
| Backing stores → GPU resources | The [`IOSurface` table](../../kernel/iosurface.h) supplies a common surface ID, mappings, plane layouts and attachments. `pages_for_gpu`, `registration_done` and `cpu_reads` in [`kernel/iosurface.cpp`](../../kernel/iosurface.cpp) show why an ID, pointer or seed alone is insufficient. GPU-backed pixels may be newer than CPU-visible pages. `SurfaceBlock` and `SurfaceWrites` in [`gpu-host.cpp`](../host/gpu-host.cpp) and [`surface_writes.hpp`](../host/surface_writes.hpp) track outstanding writers by queue and sequence alongside the CPU generation. The guest bundle can also copy a surface and write it back, as the [PencilKit patch](../patches/reims-vgpu/bundle-write-back-process-private-copy-fallback-IOSu.patch) shows. |
| `backboardd` → Metal command translation | [`kernel/gpu.cpp`](../../kernel/gpu.cpp) forwards reims-vgpu accelerator operations through [`gpu_link.h`](../../kernel/gpu_link.h). In `Host::new_client`, the host identifies the peer with `SO_PEERCRED`. The client owns a context, blocks and queues. In `Host::call`, `Submit` and `SubmitBatch` handle object lifecycle and queue publication. Command-buffer work also travels through the queue ring. The reims-vgpu decoder in `crates/reims-vgpu/src/graphics/decode/cmdbuf.rs` (in the pinned checkout) sees render descriptors, draws, bindings and resource references before Vulkan lowering. Core Animation layer identity, remote context ownership and animation state must be observed upstream. |
| `backboardd` → framebuffer | [`kernel/iokit.cpp`](../../kernel/iokit.cpp), `SwapBegin` and `SwapEnd`, decode the swap ID, up to four scanout IOSurface IDs with source/destination rectangles, requested presentation time and shared-event waits/signals. `Composer` handles detached YCbCr layers such as video. For regular composition the main surface is the result of Core Animation's GPU work. `swap_end` pins the sources and dispatches asynchronous presentation. This is a reference-output boundary, even though the pixels might still be in flight. |
| Framebuffer → Android → Core Animation | `present` selects the active panel and calls `gpu::swap_surface` or `gpu::present_surface`, or publishes a panel-link scanout. `kSwap` in [`gpu-host.cpp`](../host/gpu-host.cpp) orders the present after the GPU writers and releases the guest buffer when safe. [`display_out.hpp`](../host/display_out.hpp) sends an Android hardware buffer with acquire/release handling. [`app/jni/display.c`](../../app/jni/display.c) applies the SurfaceControl transaction. `IDPT` feedback returns actual present fence timing to `frame_info_tell`. [`SwapImages`](../host/swap_images.hpp) already declines exact timing when it cannot attribute an image to a particular swap. Preserve the uncertain state in new traces as well. |

The Duo also has a display transition boundary. `shows` in `kernel/iokit.cpp` follows panel power and hinge state and selects the next fresh picture of the chosen display. The configured relays admit only matching picture dimensions. The guest canvas, active Android layer placement and current display generation are all required for a frame comparison. The relays, frame timing feedback and event lifetimes can remain in use if an alternative renderer produces the correct image through the existing swap contract.

## What can be observed safely

1. **Transport probe.** Start with a guest fixture that creates a known remote context in a second process. Give it a small IOSurface-backed layer, alternate labeled generations, start one timed transform, move its host layer above and below a local layer, then destroy and recreate it. In `mach_msg`, record fixed-size metadata for successfully enqueued messages involving the fixture and `backboardd`. Record sender and destination task lifetimes, stable port ID and generation, message ID, descriptor types and lengths, and a sequence for send and dequeue. Where the receiver is unknown during enqueue, use the verified dequeue owner. Join memory entry and IOSurface create/map/release metadata when a descriptor resolves to them. The fixture should establish where data flows, how synchronizing commits complete, and which writes occur without a new pixel allocation. Carry no raw messages, pointers, surface pixels or unrelated service traffic in this probe. Avoid synchronous logging, allocation and extra waits under the IPC lock. Ring overflow marks a gap.
2. **Scene probe.** For the exact firmware build, locate a call site in `backboardd` after remote transactions have been applied and at the display's animation evaluation time, before the first Metal work to be replaced. It might yield a resolved render list instead of a layer tree. First observe calls, timestamps and generated fixture IDs. Verify on the fixture that visible mutations, removals, ordering and animation samples reach the hook. Record how render jobs move across threads. The SpringBoard-only guest library injection used for [`DuoHomeRefresh.m`](../../guest/panel/DuoHomeRefresh.m) provides a repo precedent for opt-in guest instrumentation. Its client-side `CADisplayLink` evidence cannot cover other processes or server evaluation. Neither a stable symbol nor a complete accessor is established here. If there is no single complete observation, keep the transport and Metal observations and leave direct rendering disabled.
3. **GPU and swap probe.** Tag source resources at their creation/import, track actual reads and writes at command-buffer decode and submission, and join output to the exact SwapEnd record. Record host client/context/queue identity and command sequence, surface ID and backing generation, final writer and any shared-event name/value. Use explicit correlation from scene frame to GPU job and trim records only when the evidence covers all writers. If a scene can spawn any work before the probe returns, the first Metal submission is already too late for a clean substitution. Compare the reference at its own ready point before its next writer can reuse the backing. Prefer a bounded, ordered diagnostic snapshot in private staging, sampled outside timed runs. Refuse a comparison if the snapshot would race reuse. Never map a GPU output and assume `SwapEnd` made it readable.

Use `(boot, render-server lifetime, display state generation, display ID, swap ID)` for published frame identity. Carry a separate scene-evaluation serial through a frame before its swap ID is known. Carry the Android link generation and image/frame sequence at the relay. Keep guest continuous ticks and host monotonic nanoseconds in their own units. A join by time proximity is useful for investigating leads. It cannot prove that a command buffer or an image belongs to a scene.

## Minimum state for a renderer

- A complete scene or resolved list for the display and target time, with remote context ownership, stable layer identity, creation/removal and applied transaction sequence. Changed properties need a prior complete snapshot. Animations and asynchronous producers may change what is visible between commits.
- Complete draw and clip order, geometry and transforms, opacity and group isolation, source rectangles and sampling, masks and corner coverage, blend equations and effect dependencies. Include below-layer inputs for backdrop filtering and the expanded footprint for non-local sampling. Either record a device-independent typed operation or reject it. A clean initial subset is ordered axis-aligned solid fills and immutable IOSurface quads with simple clipping and verified premultiplied over blending.
- For every input and output, bind lifetime plus content generation, size, format, plane layout, color space and transfer, and acquire/release state. Include surface aliases, backing reuse, resource views, completeness of indirect inputs and the dependencies of filtered tiles. Keep both XR10 color and alpha planes through intermediate composition even where the eventual scanout reads color alone. Compare pre-relay planes and match the final relay color path separately.
- Follow the existing guest scheduling and display configuration. A missing generation, unsupported effect, ambiguous writer, detached layer, mode change or incomplete input falls back for the entire frame. New or changed layers invalidate the affected output and all dependent filter footprints. Loss of state invalidates the entire cache.

Keeping the transaction server in charge avoids replacing remote context registration, animation evaluation, commit acknowledgments and display policy in the same experiment. The later switch would need to choose before the first original rendering command, own the exact destination image and signal the producer event once when all replacement writes complete. It must keep the old release event, preserve queue lifetime, and keep the original renderer's resources live. Before commitment, an ineligible or late frame can use the original path. Once replacement commands can write the destination, any transition back needs a proven retirement boundary or a fresh destination. Racing a second writer on the same surface is invalid. If rerendering is already too late, drop via the existing presentation contract without inventing a successful present, then rejoin the original path on a known-good frame.

## Existing recordings

Re-running [`duo_dependencies.py`](duo_dependencies.py) on the preserved `graph` diagnostics yielded the following counts. These are intra-command-buffer binding patterns. Actual shader reads require independent evidence.

| Case | XR10 reloads | Unknown producers | Shared-ID chains | Other chains | Feeds second only |
| --- | ---: | ---: | ---: | ---: | ---: |
| Inner Home grid, 1688×1902 | 1,438 | 410 | 569 | 189 | 250 |
| Cover Home, 780×1828 | 665 | 211 | 132 | 317 | 0 |

Other classifications account for the remaining entries. The common inner chain with 822×636, 832×704 and 416×352 intermediates occurred 222 times. The prior [UV measurements](HL.md#retained-findings-on-the-v2436a) also show sampling well outside the destination rectangle for some draws. These facts rule out an identity-coordinate tile copy as a general solution and show why every transformed footprint and generation matters.

On `b2-001-inner-grids`, 470 guest swaps joined to 470 host draws by swap ID. [`duo_cadence.py`](duo_cadence.py) found 163 swaps submitted at or after their requested time and 108 of the 469 request intervals near 8.3 ms. The diagnostic trace had medians of 17.21 ms from SwapEnd queueing to host request entry, 14.59 ms from present posting to draw notification and 36.17 ms from SwapEnd queueing to the end of the host request. Treat these as separate distributions for distinct stages. They show misses before relay as well as work after SwapEnd. Measuring a replacement backend requires its actual presentation trace. [`hl_pack.py`](hl_pack.py) retains timing and aggregate clear/reload costs. Scene and pixel replay need a separate capture. The solid-rectangle Vulkan fixture in [`ca_lab`](ca_lab) verifies its algorithm on a constructed scene. Admission of a real Home frame requires its own resolved state.

On a checkout with these local recordings, the following commands reproduce the aggregate analyses.

```sh
python3 gpu/perf/duo_dependencies.py --all-reloads 1688x1902 build/hl/graph-000-inner-grids/gpu-host
python3 gpu/perf/duo_dependencies.py --all-reloads 780x1828 build/hl/graph-001-cover-home/gpu-host
python3 gpu/perf/duo_cadence.py 1 build/hl/b2-001-inner-grids/{ikernel,gpu-host}
```

## Validation and release gate

1. On the controlled two-process fixture, require a complete snapshot and exact association for every intended observation. Exercise content updates under the same IOSurface, remote context removal and recreation, port reuse, and an animation that evolves while its client is idle. Inject an observer drop, missing event and stale generation. Each must preclude comparison or admission. `tests/guest/surfaceport.c`, `tests/host/surfacewritestest.cpp` and `tests/host/swapimagestest.cpp` cover relevant primitives.
2. Keep the original compositor and display as the reference. Replay immutable, authorized fixture inputs off-device. Shadow-render into private outputs and check both planes at the producer boundary. Use exact comparison where the arithmetic matches. Any color tolerance requires a specified rounding rule and independent alpha/edge checks. Record exact and ambiguous frame associations, coverage and failures. Successful sparse samples give no guarantee about the frames surrounding them.
3. Measure candidate coverage on inner and cover Home, Today, App Library, Settings and transitions on a provisioned lab phone. Include folds, animation interruptions, lock/unlock and resume, daemon and host restart, and one app that presents remote Metal content. For an early subset, test these to prove that unsupported frames fall back. Preserve transition frames and visual vetoes for status bar, widgets, wallpaper and blur effects. Scripts in [`HL.md`](HL.md) already distinguish requested cadence, acquire, actual presentation and bad layout.
4. Enable replacement only under an opt-in, firmware-scoped flag after shadow equivalence succeeds. Remove instrumentation from performance measurements. Use randomized independent runs with matched thermal state and report coverage, frame deadline misses, actual fresh presents, 1% low, latency and any new copies or input stalls. Disable by default unless the holdout improves while preserving layout and timings. Rollback is the unmodified renderer on the same display path, with a fresh generation after loss of state. Capture failure never prevents fallback.

## Choosing the first intervention · 2026-12-31 UTC

The two approaches can share a Vulkan renderer. They differ in when it
receives work and which invariants must be recovered.

* Specialization can retain CA's draw order and display policy. Record a
  candidate before it has been lowered into an opaque Vulkan secondary
  command buffer. In the current Metal translator, deferring the primary
  render pass until `execute_secondary` still leaves encoded draws in the
  secondary. A transformation that changes the draws needs earlier input.
  Measure capture and planning costs as well as any removed GPU work.
* Owning composition requires the resolved display scene before the first
  original write. At IOMobileFramebuffer `SwapEnd` in
  [iokit.cpp](../../kernel/iokit.cpp) the guest supplies surfaces and
  synchronization. Reprocessing that output keeps the original work.
  The earlier per-display observation point remains unverified. First
  compare private outputs without altering any presentation event.

In a fixed Home swipe sequence, the `dependencies` profile on the synced
`075ad957` APK reported these diagnostic costs. A swap here is a complete
interval between drawn swap anchors in the input window. Count buffers
by GPU start time and clip union busy time to the whole window. Each
reload contributes its own pass duration once, even when the pass also
precedes another reload. All timings in the table are ms per swap.

| Panel | Swaps | GPU busy | Initial XR10 | Reload XR10 | Reload with a possible return path | Other producer feeding reload only |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Inner grids | 557 | 14.820 | 3.640 | 6.404 | 4.522 | 1.725 |
| Cover Home | 1,421 | 6.183 | 2.698 | 1.475 | 1.087 | 0.024 |

A possible return path means that intermediate texture bindings connect
the XR10 target to a texture bound during its reload. This includes
ambiguous shared IDs. The inner count was 1,279 of 1,727 reloads, of
which 428 had a binding path in the command buffer prefix with no known
earlier XR10 producer in that buffer. The prefix test never joins IDs
across buffers. It does not establish that the shader executed a sample.
The remaining columns need not sum to the reload duration because unknown
producers, incomplete records and one-sided bindings are separate cases.

These are whole draw stages including effects, blending and tile traffic.
They give no direct estimate of removable bandwidth. As a sensitivity
check, subtracting even the entire 6.404 ms of inner reload passes from
the observed busy time leaves 8.416 ms under a fixed workload. This is
already beyond a 120 Hz interval. Investigate the first composition and
intermediates alongside any reload optimization. The smaller cover GPU
time also warrants a separate look at producer and display cadence.

## Backboardd capture and replay · 2026-12-31 UTC

The new diagnostic build observes Reims' command buffer at two boundaries.
It reads the guest Metal descriptor before `beginRenderPass` and records
selected operations immediately before append. Its first draw timestamp
precedes encoding that draw to the wire. Backboardd composites clients
other than SpringBoard. The operator verifies Home at both ends of the
gesture plan. The selection is by process and canvas dimensions, with no
claim of per-layer ownership, absolute first work in a frame, or a
decoded CA transaction.

* The ordinary bundle builds with no observer calls. For the lab build
  run `scripts/build-gpu.sh ca-lab` after preparing the normal GPU and
  installer builds. Package with `IDROID_CA_LAB=1 scripts/build-apk.sh`.
  For an additional SpringBoard callback probe, also set
  `IDROID_CA_HOME=1` when packaging. This compiles a temporary status
  bar dylib into the lab APK assets. Save a copy of the normal APK
  independently and reinstall it after testing. Profile cleanup restores
  launch flags only.
* In a Duo trial, use `--profile tasks` with the first lab APK or
  `--profile tasks-home` with the second. The latter also enables the
  XR10 area shadow measurement. Both profiles are excluded from policy
  comparisons. The collector arms private files just around the gesture
  sequence, refuses preexisting files and removes its scratch files.
  Keep every recording, screenshot and trace local in ignored build/.
* CATASK2 contains the command buffer and resource names, main attachment
  state, two auxiliary descriptors, thread ID, clock, draw order, binding
  offsets, viewport and scissors. Unhandled payloads retain the opcode
  alone. No mapped texture content, index data, shader binaries, vertex
  bytes, application text or guest addresses are serialized. The file
  limit is 32 MiB per Metal stream. CATASK1 was limited to 16 MiB. A pass
  over 8,192 words is omitted. Serial discontinuities invalidate timing
  joins across them. A capped file is a censored prefix.
* The Android sampler is optional. Build `ca_lab/task_cpu.c` with the
  Android NDK arm64 clang at API 29 and set `IDROID_CA_SCHED_HELPER` to
  that executable when invoking the trial. The helper runs as the app,
  samples only the two selected processes and exits after 30 seconds.
  Its cost is measurable. Discard comparisons with uninstrumented trials.
* `hl_producer.py EPISODE...` joins unique consecutive drawn swap IDs
  to measured presentation gaps. `hl_scopes.py EPISODE...` adds native
  scopes, optional CPU samples and optional SpringBoard spans. The
  latter cover main-thread calls lasting at least 100 µs. A call can
  enclose another one. Use interval unions within each family and never
  add per-family medians. A swipe bracket measures shell-command time.
  It does not establish touch arrival or input-to-photon latency.

### What the Vulkan path verifies

Run the following at the repository root on a Mac with the lab environment
configured. Use only an authorized, idle USB device and a trusted driver
directory from its iDroid build. The replay does not acquire a surface.

```sh
lab=gpu/perf/ca_lab
"$lab/run-mac.sh" 345
"$lab/build-android.sh" build/ca-android
python3 "$lab/tasks.py" "$inner" "$cover"
python3 "$lab/replay_clips.py" build/hl-vulkan-lab "$inner" "$cover" --seed 7853
python3 "$lab/replay_clips.py" build/ca-android "$inner" "$cover" --seed 7853 \
  --usb "$ANDROID_SERIAL" --turnip build/gpu/driver --rounds 6
```

Here `inner` and `cover` are private metal-tasks.bin files. The Android
reader checks the driver ID and fails if the shim fell back to another
driver. The input exported to the offscreen executable contains only
ordered clip rectangles and dimensions. Every set bit identifies one
draw that *may* cover that pixel, retaining duplicates and painter order.
A separate CPU row painter checks every bit in every 32-draw plane after
GPU completion. The test poisons the output before each dispatch. The
compact variant expands the actual GPU table through the axis indices
during verification. The verifier and readback are outside GPU timings.

A rectangle alone cannot tell whether a fragment was generated or
discarded, what it sampled, which color attachments it changed, or
whether a subsequent effect depends on it. No production work is
removed by this test. Transformed vertex footprints, texture versions,
blend and sampler state and reference colors for both XR10 planes are
still needed before a real frame can be admitted. Unsupported command
sequences stay on the original rendering path.
