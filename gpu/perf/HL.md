# Duo rendering experiments

See the [upstream history](../../docs/duo-upstream.md) for PR dependencies and backports.

The learning step belongs to the coding agent. The device runs the native implementation
and reports evidence. No model runs in the guest. This follows Jiayi Weng's
[Learning Beyond Gradients](https://github.com/Trinkle23897/learning-beyond-gradients/blob/main/learning-beyond-gradient.md)
and the [discussion of generalization](https://x.com/Trinkle23897/status/2138187184964256041).
A sweep of flags, a statistical model or a benchmark alone does not implement that loop.

## Operator protocol

1. Inspect the last failure, the code at its revision, the raw observations and the
   compact ledger. State a falsifiable dependency, failure mechanism and fallback. Edit a
   native algorithm, its observations or both. Include a reproducer and an invariant test.
2. Build the native parts and APK, using the normal project build on the host. The
   operator can supply an executable builder via `--build`. It must write a fresh APK
   at `$HL_APK`. Record the changes in Git including new files before the run. The
   local trial also records the patch and hashes. Use a signing key matching the
   existing install. Do not clear data, overwrite the main branch or publish a release.
3. Run one fixed reference, one training sequence and independent validation.
   Repeat in reverse order, matching thermal status, battery temperature, cadence
   instrumentation, OS, driver, home layout and awake charging state. Stop on visual
   defects. Report the first failure even if another attempt succeeds.
4. Use the measurements to change the algorithm. Preserve failures, reject regressions
   and simplify or remove code without demonstrated value. Re-run the untouched
   validation distribution and a clean boot before considering a default change.
   If a validation failure informs a new rule, reserve a new holdout seed.
   Summarize the mechanism, applicability, caveats and rollback in the ledger.

### Local lab

Use a provisioned, unlocked V2436A with the fitted Duo desktop in front, USB debugging,
a debuggable APK and an initially unfolded device without a state override. The case
coordinates and visual checks are for the Chinese light Settings and the specific Home
grid on this fixture. Unknown layouts are rejected. The harness takes the foreground,
restarts the guest for a named profile, performs gestures, opens Settings and can switch
panels. Keep personal data out of the fixture. Only one process holds the USB lock.
The phone must support Android's device-state commands. These simulate display changes.
They cannot test hinge angle, speed, mechanical transitions or the touch hardware.

Use Python 3.10+, Pillow, adb and an NDK clang. From the repository root on macOS:

```sh
mkdir -p build
"$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/darwin-x86_64/bin/aarch64-linux-android28-clang" \
    -O2 gpu/perf/monotonic-ns.c -o build/hl-clock
trial() {
    python3 gpu/perf/hl_trial.py --serial "$ANDROID_SERIAL" --helper build/hl-clock "$@"
}
trial --trial original --profile baseline --split fixed --seed 345 \
    --hypothesis 'Full renderer with original relay' --cases inner-today inner-grids cover-home
trial --trial policy --profile queue --split fixed --seed 345 \
    --hypothesis 'Bound waits to the predicted worker tail' --cases inner-today inner-grids cover-home
python3 gpu/perf/hl_review.py build/hl original policy
python3 gpu/perf/hl_review.py build/hl original > build/original-replayed.jsonl
trial --trial training --profile baseline --split train --seed 1961 \
    --hypothesis 'Explore page boundaries' --cases inner-grids inner-app-library cover-home cover-today
trial --trial heldout --profile clean --split validation --seed 9223 \
    --hypothesis 'Recheck layout and transitions across both panels' --cover-boot \
    --cases cover-home inner-fold cover-fold inner-settings-fold cover-settings-fold
```

Use `--apk build/experiment.apk` for a verified in-place install with adb. The builder
is optional. The harness verifies package name and installed digest. Approve a device
installation prompt locally if required. To revert the APK, reinstall the last
known-good signed build with the same package and matching version requirements.
Original boot arguments and panel state are restored on normal exit or a failed case.
The installed APK remains. Save the argument files separately before disruptive
experiments in case of a power loss or cable disconnect.

Use `--repeat` for sustained runs. Random splits perturb duration, direction, distance,
start page order and application history. The fixed route is twelve alternating
850 ms drags. Reuse a seed only for matched pairs. `--profile current` uses the
already booted guest, records its configuration hashes and does not infer which
policy is active. The review tool vetoes unclassified comparisons by default.

| Profile | Purpose |
| --- | --- |
| clean | Original clean arguments. Use for final presentation timing. |
| baseline | Same native path, with host frame traces, guest cadence and every command buffer timed. |
| queue | Same instrumentation with experimental native SwapEnd pacing. |
| ca, ca-trace | SpringBoard interaction demand. The trace variant adds verbose guest logging. |
| xr-shadow, xr | Defer eligible XR10 loads to measure draw bounds or apply proven smaller areas. |
| dependencies, batch, uv | Probe attachment edges, draw groups or pre-filter coordinates. Exclude from timing claims. |
| turnip-gmem, turnip-sysmem, turnip-profiled | Compare Turnip placement using the dependency trace. Use the SAFE preset as the control and confirm the loaded driver. |

## Reading feedback

`build/hl/trials.jsonl` stores the case, plan, APK identity, argument digests, hypothesis,
thermal, memory, CPU ticks, GPU load samples, presentation, queue and layout evidence.
PNG files, app traces, patch and build logs remain local. Keep only sanitized summary data
in Git. The screenshot checks cover the settled fixture and cannot certify every
transition frame, visual effect or widget lifecycle. Require visual review in addition
to these checks. The review tool never promotes a candidate.

* `window_fps` divides unique post-command layer presentations by the entire command
  window. `fps` uses only the duration between first and last fresh presents. Count
  each ready timestamp once, then each presentation timestamp once. Neither proves
  that two separately drawn buffers had different pixel content. 1% low is the reciprocal
  of the mean of the slowest ceiling-one-percent of inter-present intervals.
* First-response values start before the Android input command. They are estimates
  for a new presentation, not proof of app readiness or physical touch-to-photon latency.
  A changing pre-input layer, incomplete history or unsteady ending invalidates a launch.
  Settings launch state uses the guest executable mapping before and after. Unknown
  process state must remain unknown. A new process can still have warm filesystem caches.
* GPU busy time is the union of command-buffer spans between complete swap boundaries,
  divided by the number of swap intervals. Includes work from other guest processes
  and internal stalls. Queue wait is scheduled to GPU start for canvas command buffers.
  Earlier XR10 overlap includes all work in such buffers. Do not sum overlapping
  windows or subtract quantiles as though they were paired. Sampled probes cannot
  furnish per-frame cost. Request intervals include consecutive
  drawn swaps in the command window. They do not identify CA's internal tier.
  The deadline test joins by swap ID and compares durations within each clock
  domain. If enqueue-to-send exceeds the guest's remaining time at submission,
  the request was late by host delivery. This gives a lower bound on misses.
* CPU ticks and KGSL readings are device-wide. Panel PSS excludes other guest processes.
  Battery readings while charging cannot establish power consumption. Keep absolute
  power unknown without independent instrumentation.
* Run `duo_dependencies.py --all-reloads CANVAS LOG` for adjacent XR10 steps. A
  binding alone cannot prove shader reads. `duo_uv.py LOG` reports observed sites.
  The recorded footprint can disprove same-coordinate reuse. It cannot certify it.
  Retaining a tile requires validity of both planes, all previous writers, transform
  and texture generations, full sampler support, shader inputs, blending and aliases.
  Unknown dependencies, interruptions, changed displays and undefined backing images
  must keep full rendering. Do not fuse across a sampled neighbor merely because the
  final destination matches. Input attachments cover local fetches only.

## Retained findings on the V2436A

These are individual December 2026 USB observations, with the same fitted canvas
and Turnip driver. They are regression cases, not thresholds to put in the renderer.

| Revision or probe | Observation | Policy decision |
| --- | --- | --- |
| 6cd0481f, XR10 area shadow | 1,232 Today, 1,806 two-grid and 703 cover reloads already saturated their render bounds. A software Vulkan fixture did reduce the area with both planes preserved. | Keep the deferred-area experiment disabled. Look beyond the draw scissors. |
| Per-draw UV probe | One 822×636 destination fetched x 23–1665 and y 609–1879 of a 1688×1902 image. Out-of-box fetch records occurred on both panels. Some sampling sites were missing and some coordinates were negative. | Reject identity reprojection and whole-pass fusion across these intermediates. Sampled extrema cannot authorize reuse. |
| 6cd0481f, first queue | Under load, 197 strict decisions on the inner grid coincided with 23.82 ms median queue wait and 37.31 whole-window FPS. | Model partial remaining work separately from full pending copies. |
| c4304a5b, worker tail | Matched thermal status 2 on the same APK. With only 21 strict decisions, two-grid FPS went from 35.25 to 39.41 but p99 went from 141.72 to 183.40 ms and 1% low from 6.52 to 4.92. Median swap-to-present stayed near 66 ms. | Reject as default. On the cover no strict decisions fired. Cover FPS differences in this comparison are noise or other state. |
| CA demand probe | 12 drags and 12 decelerations ended with the link released. All 1,484 target intervals were 120 Hz. The instrumented presentation window reached 93.49 FPS. | Vote lifetime and presentation are distinct. Never credit target callbacks as presented buffers. |
| Fold validation | A blank Calendar blocked navigation on a baseline run. Returning to the inner panel while Settings was open could remove its status bar with either CA policy. | Keep visual vetoes independent of timing. Never replace a failing run with the retry. |

A future renderer needs direct evidence of resource generations and *backward*
dependency footprints per affected tile. A pixel-conservative fallback must include
the alpha plane and unknown writers. A lower number of queued frames alone cannot
make a 15–17 ms GPU workload fit in an 8.33 ms period.

### Replaying launch and unfold regressions

The Settings trial takes a pair of stable layer snapshots before each input. It
waits for at most six extra polls, sends one input and records every extra sample
at the end. This can also be requested with `app-transition.py --quiet-retries 6`.
It does not restart the timed action. Unknown timestamps, missing history or
incomplete settling still fail the timing gate. Idle gaps after the last motion
can be part of the observation, so do not report these as active animation FPS.

The failing Settings transition went through temporary landscape with a zero
safe-area inset and a hidden status bar. Restoring portrait and a positive inset
was insufficient by itself. The visible controller still wanted the bar shown.
A bounded appearance update after safe-area recovery fixed the captured case
(988c6c61). A clean validation run including opening twice, switching panels
in Preferences, scrolling and exiting passed twelve layout checks. The first
fresh presentation still took 788 ms on a cold process and 379 ms on a warm
process in that run. Keep this as an input latency counterexample. This
does not resolve blank Home widgets or validate physical hinge transitions.

Full binding traces yielded 1,438 observed inner reloads, including 410 with
unknown producers. Of those reloads, 115 had a single fresh private scratch
producer with no recorded texture bindings, no interruption or second
attachment, and a read at the next draw. The neighboring stages including
that producer occupied 354.48 of 6,635.61 ms of recorded pass time in this
diagnostic capture. Another 121 superficially similar cases had an extra
attachment and failed that screen. None of 665 cover reloads passed.
See `isolated_producers` in the replay. A hit is a reason to investigate
indirect buffer dependencies and aliasing, never authority to move a draw.

The lab now sets `IDROID_REQUIRE_HISTORY=1` to reject a gap in successive
SurfaceFlinger snapshots. A pair must share a valid present and ready timestamp.
This cannot certify continuity retrospectively for earlier captures.

## Offline iteration on a Mac

Keep the phone out of the algorithm edit loop. Pack measured episodes from a
previous `hl_trial.py` run. The following names refer to the local recordings.
Supply trial names from your own ledger on a fresh checkout.

```sh
python3 gpu/perf/hl_offline.py build/offline-a --train b2 q4 \
    --hypothesis 'Predict unfinished work by the number and kind of pending passes'
# After freezing the implementation, evaluate another recording once.
python3 gpu/perf/hl_offline.py build/offline-b --train b2 q4 --holdout ca1 \
    --hypothesis 'Check the same predictor on the CA demand run'
# Iterate on the already packed training input, without Python, APK or ADB.
c++ -std=c++20 -O3 gpu/perf/hl_replay.cpp -o build/hl-replay
build/hl-replay build/offline-a/train.gpu 1000
# Independent Vulkan correctness fixture with a randomized layer stack.
gpu/perf/ca_lab/run-mac.sh 345
```

The runner keeps the hypothesis, source snapshots, hashes, trace identity,
timings and CSV results. Never use the held-out output to tune the same
round. The measured b2, q4 and ca1 trials had different policies and used
the same gesture script. This tests another recording, not generalization
to unknown workloads. Reserve fresh randomized device runs for that.

### What can be learned from each environment

* Edit a native class in `hl_policy.h` and add it to `hl_replay.cpp`. Each
  case starts with empty state. Input at schedule time consists of the
  timestamp and counts of clear and reload stages. Only earlier retirement
  events reveal actual start and duration. Predict GPU queue wait and work
  per XR10 command buffer. The fixed 8.33 ms horizon is a diagnostic for
  one buffer, not the CA deadline or the cost of an entire frame. Compare
  absolute errors, missed overruns and false alarms. Inspect long tails.
* A second calculation replays the observed execution order with measured
  gaps and submission times fixed. Subtracting entire clear or reload stages
  is a deliberately impossible cost bound. Only complete buffers inside the
  swap window contribute reductions to the busy-time total. Queue estimates
  include earlier work. This tests sensitivity under a fixed producer. It
  cannot predict new issue order, CPU responses, thermal changes, power or
  display FPS. Trace compilation rejects sampled, ambiguous or invalid data.
* The headless Vulkan fixture uses the Android SDK emulator's llvmpipe and
  NDK glslc. Set ANDROID_HOME and ANDROID_NDK_HOME to override the defaults.
  The workload has up to 32 ordered, premultiplied solid rectangles. It
  exercises translation, reordering, clipping, transparency, removal, edges
  and cache invalidation. It uses signed color deltas from code 384, a
  separate alpha value and integer round-to-nearest after each operation.
  The two outputs use 32-bit words for inspection. They do not reproduce
  Metal half rounding, attachment layout or real CA shaders. An independent
  CPU renderer paints all layers for every pixel. Reject even one differing
  channel. Counts of 8×8 tiles measure dispatched work only.
* A real CA backend must obtain a complete supported scene before selecting
  this kind of algorithm. The synthetic scene has no unknown resources.
  Missing state or unsupported content must select the original renderer
  and invalidate previous tiles. A binding sample cannot opt a real frame in.
  Neither host tool enables an experimental renderer or changes the device.

### Decision after the first offline round

The extrapolated queue tail drifted when predicted work completed before real
work. Counting the outstanding commands by stage composition and anchoring
the timeline to actual completions reduced two-grid median absolute queue
error on ca1 from 8.064 to 2.180 ms. P95 was still 9.299 ms. Keep the
predictor offline. In b2, deleting all reload cost still left 9.528 ms of
GPU work per inner swap. Investigate the first composition too.

There are two different integration points. The translator sees Metal
encoders before Vulkan submission. A specialized path there must preserve
both planes, all resource dependencies, fences and presentation semantics.
At `kernel/iokit.cpp` SwapEnd, the panel already has IOSurface IDs, not
the complete animated composition graph. The framebuffer Composer handles
detached YCbCr layers. Replacing that stage cannot recover earlier CA work.
A replacement compositor first needs a read-only reference stream from
before rasterization, including per-layer time, transforms, clipping, masks,
filters, texture generations and cross-process ordering. Preserve CA and
compare shadow output before considering any switch.

### Checking an independent QuartzCore reference

The macOS command above also runs a controlled, offscreen `CALayer` tree.
The program reads layer state before rasterization and checks **every** output
pixel against a separate `renderInContext:` bitmap, including clean tiles.
The three layers exercise movement behind a card, removal and reinsertion,
edge clipping and transparency. Rounded corners and subpixel translations
must reject the whole frame. A rejected frame invalidates the cache.

This is a restricted color test. The reference is premultiplied sRGB8 with
primary endpoints and one translucent layer. For those values the comparison
maps a channel byte to `384 + 2 * byte` and checks alpha separately.
The synthetic signed-code tests still exercise the wider logical range.
Neither oracle establishes equality for an arbitrary guest XR10 shader.
The model tree is local to the test. The [CA integration study](CA_TAKEOVER.md)
describes the missing scene and resource information for a SpringBoard frame.

### Offline trial · opaque visibility, 2026-12-31 UTC

| Item | Observation |
| --- | --- |
| Reference | `de4a72e9`, the unpruned planner. macOS, emulator llvmpipe (LLVM 21.1.4, 128 bits), 509 × 457, 8 × 8 tiles. |
| Hypothesis | A solid with alpha 255 that covers every valid pixel of a tile removes all dependence on earlier layers in the supported source-over model. A stationary solid can also hide damage. |
| Change | In `ca_lab/scene.h`, replace the layer mask and dirty bit on that proof. Keep the covering layer's own change. Old extents, partial coverage and translucent layers cannot reset either value. |
| Failure cases | The initial native comparison rejected unintended half-pixel positions and caught reversed bitmap rows. Use integral edges and an explicit context transform. Fractional edges and rounded corners still reject. |
| Reproduction | Run `gpu/perf/ca_lab/run-mac.sh SEED` at both revisions. Development seed 345, held-out seeds 11629, 918273, 4659, 773421, 20076. These vary positions within the same scene family. |
| Correctness | All 41,870,340 held-out native pixel comparisons matched. All 60 unsupported frames rejected. A repeat reproduced every count. Separate signed-code comparisons also passed. |
| Decision | Keep the algorithm in the offline lab. No change to guest or display code. For rollback, use the planner from the reference revision. |

Counts below sum the five held-out runs. Each layer visit is one set bit
in a dispatched tile's mask. A new generation or a rejected prior frame
requires a full pass. All runs compare whole images.

| Work | Reference | Candidate | Reduction |
| --- | ---: | ---: | ---: |
| Layer visits during full passes | 50,082 | 47,381 | 5.39% |
| Layer visits during updates | 28,254 | 22,744 | 19.50% |
| Dispatched tiles, all passes | 322,503 | 319,827 | 0.83% |

Most output tiles still need a write. These counters cannot establish
device bandwidth, XR10 timing or FPS. Textured, sampled or filtered layers
would need independent evidence of coverage, opacity and input dependencies.

### Repeat on a provisioned iPhone Duo guest

With the Android SDK, an iOS SDK and the debuggable Duo app installed, select
the USB device with `ANDROID_SERIAL` and run from the repository root.

```sh
scripts/build.sh
gpu/perf/ca_lab/capture-duo.sh 345
gpu/perf/ca_lab/run-mac.sh 345 build/hl-vulkan-lab/ca-duo-345.bin
```

The capture runs the fixture in its own ikernel scratch directory with
the app's Duo firmware. It requires neither an app update nor a panel.
It stages a small guest executable in a new temporary directory, reads its
own layers and offscreen reference images, then removes its device files.
A complete local recording is about 32 MiB. Keep it under `build/`.
The final command replays it without a device. It accepts the fixture's
fixed little-endian header, seed, frame order and bounded layer counts.
A partial transfer, wrong pixels or extra records must fail the run.

On 2026-12-31 UTC, USB captures on V2436A with the synchronized kernel and
the six seeds above produced 216 exact comparisons (50,244,408 pixels) and
72 expected rejections. Replaying the recordings reproduced the macOS
layer and tile counts. Corrupting the seed, sequence, layer count or a
single pixel, truncating a frame and adding trailing data all failed.
This exercises the iOS framework on the device. It does not measure the
phone's GPU, capture SpringBoard or switch the production compositor.

### Offline trial · inline uniform tiles, 2026-12-31 UTC

On development seed 345, 7,607 initially dispatched tiles had a single
source covering the entire clipped tile. Another 46,455 had no layer.
Both cases have an exact result before dispatch. Empty means transparent
black (XR code 384 on every RGB channel). A sole constant premultiplied
source over transparent black retains its own RGB and alpha. A write is
still necessary when content disappears. The planner stores the literal
in the existing 16-byte tile record. The shader takes one uniform branch
and writes both planes. Partial edges and multi-source tiles use the
ordered blend loop. The admission checks and invalidation rules are unchanged.

The first experiment handled only the single-source case. Its full-rebuild
median fell from 389 to 346 µs, but p95 rose from 665 to 698 µs. Sending
empty tiles through the same literal path removed the common empty loop
and conversion. Keep this second variant in the offline lab only.

| Six alternating rounds on five held-out recordings | Baseline `9d250791` | Literal fills `709010d5` |
| --- | ---: | ---: |
| Full rebuild, 450 frames per arm, median / p95 µs | 407 / 802 | 246 / 370 |
| Nonempty update, 360 frames per arm, median / p95 µs | 167 / 300 | 113 / 159 |
| Median CPU plan, full / update µs | 2.44 / 3.33 | 6.33 / 4.50 |
| Full / update layer visits per five recordings | 47,381 / 22,744 | 10,332 / 5,017 |
| Dispatched tiles per five recordings | 319,827 | 319,827 |

The times include planning, submission and waiting on macOS llvmpipe
(LLVM 21.1.4), excluding input reads, counters and pixel comparison.
Each arm also had 270 updates with no dirty tiles. These remain in the
records and are excluded from the active timing distribution. A separate
run gave 380 → 234 µs full and 161 → 111 µs update medians. Host load
affects tail times. CPU planning got more expensive and output writes
did not decrease. These numbers cannot establish an Adreno speedup or
a reduction in SpringBoard XR10 reload traffic. The six guest recordings
still match on all 50,244,408 admitted pixels, with 72 frame rejections.
To undo the experiment, use the reference build. No panel code selects it.

Reproduce from the repo root with the six recordings already under
`build/hl-vulkan-lab`. Set `ANDROID_NDK_HOME` to the same installed
NDK for both builds (r29 in this experiment). The baseline is built
under a scratch directory, leaving the working tree intact.

```sh
ref=$(mktemp -d "$PWD/build/ca-reference.XXXXXXXX")
git archive 9d250791 gpu/perf/ca_lab | tar -x -C "$ref"
"$ref/gpu/perf/ca_lab/run-mac.sh" 345
gpu/perf/ca_lab/run-mac.sh 345
python3 gpu/perf/ca_lab/benchmark.py "$ref/build/hl-vulkan-lab" \
    build/hl-vulkan-lab build/hl-vulkan-lab 11629 918273 4659 773421 20076 \
    >build/ca-benchmark.json
```

### 2026-12-31 · main c3754675 integration

The [sync ledger](../../docs/duo-upstream.md) separates upstream history,
the two open dependencies, adaptations and earlier backports. On this fixture
the first build at `2b31f0e9` could not start the first guest task. Main's
#6170 addressed the console error. After the next merge the phone status
bar default misplaced the inner clock. `cd251c87` restored the split bar
but the two display widths still interfered with each other during folds.

The following USB runs used a local r29 APK at `075ad957`, version code
2438, SHA-256 `c54ed75aa12163d2b8ec8bf032415ba94a20761bfb7185ba8bfd7721f2493bbb`.
The arm64 V2436A was physically open. Panel switches used Android device-state
overrides. The current profile had the normal core assignments, no GPU counters
and no diagnostic clock changes. The two runs use the fixed fixture starting
at seed 345. The entries are full-window presentations from SurfaceFlinger.
They describe individual cases, with no matched pre-merge control.

| Trial and case | Thermal, battery °C | FPS | p50 / p95 / p99 gap ms | 1% low |
| --- | --- | ---: | --- | ---: |
| sync-dual-bar-075a · inner-grids | 1, 32.7–33.0 | 39.37 | 16.67 / 75.02 / 141.71 | 6.24 |
| sync-dual-bar-075a · cover-home | 1, 33.2–33.3 | 90.66 | 8.33 / 16.66 / 41.65 | 19.51 |
| sync-panel-bars-075a · inner-settings-fold, scroll | 0, 32.9 | 79.63 | 11.12 / 19.45 / 27.79 | 20.95 |
| sync-panel-bars-075a · cover-settings-fold, scroll | 0, 32.9–33.0 | 97.59 | 8.33 / 16.66 / 24.99 | 28.81 |

The first two Home trials on the previous APK had invalid cover history.
Polling every 200 ms alone did not recover it. An input lane at 58% height
could hit the host handle. Use 74% height for the twelve alternating fixed
cover gestures and retain the plan with the trace. Do not pair with the old
route. A separate `sync-cover-lane` run on `cd251c87` reached 96.37 FPS
on the cover but failed the Home status check on returning from Settings.

On the new APK `sync-bars-075a` stopped because the old Settings probe
expected the stale inner width on the cover. Replaying both screenshots
with `71f66b22` rejects the stale clock near 40% and accepts the legible
clock near 18% only with the indicators at the other edge. Both directions
of the Settings switch then passed in a separate run. The first Settings
tap to first new buffer took 328 ms on inner (warm) and 300 ms on cover
(process state unknown), including input command overhead.

Both multi-case runs above ended with **invalid** handoffs after returning
from cover Home to inner Today. The small Calendar on the right was missing
even though the large Today calendar was present. A navigation attempt also
showed empty App Library groups and only one icon column on the second Home
grid after returning. No timing from these failures qualifies for promotion.
The 120 Hz, widget and physical-fold requirements remain open.

### Offline follow-up · constant writes

Two new guest recordings (810135, 533893) collected with the synced kernel
matched all 16,748,136 admitted pixel pairs, with 24 expected rejections.
Six alternating rounds of the reference and literal-fill implementations
above gave median full / active update times of 463 / 193 and 289 / 132 µs
respectively. These recordings use the same bounded model-tree contract.

Three temporary planner and shader changes tested horizontal grouping
on the development recording (345), twelve alternating rounds each. All
three preserved both planes. The planner only grouped contiguous dirty
tiles of equal inline RGB and alpha on the same row. The CPU packing cost
was included in the synchronous dispatch window. Times below are µs on
llvmpipe, paired separately with the ungrouped literal implementation.

| Candidate | Full p50, reference → candidate | Full p95 | Update p50 | Update p95 |
| --- | ---: | ---: | ---: | ---: |
| One group loops over each equal run | 221 → 275 | 326 → 346 | 108 → 106 | 146 → 163 |
| Up to four adjacent stores unrolled | 272 → 231 | 550 → 1106 | 122 → 117 | 264 → 376 |
| Eight tiles with one lane per column | 250 → 447 | 458 → 773 | 117 → 143 | 188 → 262 |

Grouping did not remove any writes. The extra scan and reduced parallelism
are possible costs. Host variability is large, particularly for the four-tile
tail. Keep the original literal path. None of the temporary variants passed
both full and update latency checks. None went into an APK.

### Visibility after the handoff · isolated follow-up

A temporary diagnostic recorded the SpringBoard cell visibility arguments,
window dimensions and positions on the fitted Duo. A right list at x=418,
width 430 on the 844-point window received 24 visible cells before a switch.
After returning it could get six visible and 18 prefetched at the same position.
Prefetch can retain the views. That count alone cannot prove a blank widget.
A separate handoff under synchronous logging produced a rotated, overlapping
desktop. Discard its timing and keep this failure distinct from the clean runs.

The temporary candidate treated the right Home page as fully visible only
when it was centered in the second slot, vertically contained, attached to
the inner icon scroll view, not editing and already reported partly visible
with a nonempty visible set. It left hidden lists, Today, App Library and
the cover under the original management. The local patch against `85ee54be`
has SHA-256 `469e1bd5d03dfa853b26adc4458da8411a66adf1ddb71961bffff81aeb3773c3`.

* Candidate, two trials beginning on inner grids, then cover page two,
  cover Home and unfold. Both showed the small Calendar beside Today.
  Restoring the unmodified `075ad957` APK and repeating the same route
  reproduced the blank Calendar.
* Candidate, two more trials returning from cover page two to inner grids.
  App Library and both grids on return passed both times. The control folded
  to cover Home and returned to Today. The small Calendar was blank, Library
  groups were empty and 14 expected second-page icon slots were missing on
  return. This route difference prevents a matched Library comparison.

This is a hypothesis about partial visibility. No policy change ships in the
app. Repeat with the same page selected on both panels, check editing, cold
launch, both animation directions, input latency and physical folds before
considering a change. Keep the visual veto even when timing improves.

### Inner hitches and XR10 dependencies · 2026-12-31 UTC

Use the fixed plan with seed 345, USB, 12 alternating 850 ms swipes,
starting on both inner grids or cover Home. Include reversals and the
transition into Today in the input window. Cover selection uses the
Android device state override. These runs do not exercise a physical hinge.
`075ad957` with the normal profile at thermal status 0 gave the following
whole-window SurfaceFlinger results. These are observations of that build,
without timing instrumentation.

| Start | FPS | p95 / p99 interval, ms | 1% low FPS |
| --- | ---: | ---: | ---: |
| Inner grids | 55.99 | 41.68 / 75.02 | 9.47 |
| Inner grids | 54.54 | 50.01 / 75.02 | 10.47 |
| Cover Home | 94.57 | 16.66 / 24.99 | 27.54 |

A separate `--profile dependencies` run at status 1 traced all command
buffers and texture bindings. It perturbs the workload and is excluded
from policy training and comparisons. See the [per-stage budget](CA_TAKEOVER.md#choosing-the-first-intervention--2026-12-31-utc).
The legacy capture tool wrote `other` for this mode. The diagnostic
replay used a separate coverage marker based on the trial plan and the
known `1:deps` profile, preserving the original evidence.

* Inner, 534 presentation intervals. All 65 intervals of at least 50 ms
  had matched consecutive swap and delivery pairs. In 61 the enqueue
  gap already reached 50 ms. Two first crossed it at send and two at
  presentation. Median coverage by the union of recorded GPU spans in
  those 61 enqueue intervals was 20.879%. Median time outside the spans
  was 58.81 ms. Cover had only two such hitches, both at enqueue.
* `gaps_50ms` identifies the first observed long interval. It cannot
  attribute a stall to CA, SpringBoard or a waiting fence. Gaps can
  include input command restarts. Inspect per-gesture input and producer
  timing next. Only consider `gpu.long_enqueue_overlap` with known
  coverage, valid timestamps and unambiguous consecutive frames.
* The median wait to start a canvas buffer was 17.716 ms on inner and
  0.685 ms on cover. Dense GPU backlog can coexist with long gaps between
  submissions. Do not add either median to the per-swap busy average.

A temporary experiment extended the right-page visibility candidate by
prefetching the remaining cells in adjacent, attached, partially visible
Home grids. The local source had SHA-256
`bdb78a5f6a5c2f2888f1cdeeff3177be6120f183d4558ccae5105f322939d7d1`.
At status 2 it reached 35.70 FPS in one trial. The second ended on an
unexpected overlay over Settings and failed layout validation. Stop and
discard. The cause of that navigation is unresolved. Reinstalling the
original APK with the same warm-up gave 28.93 and 38.17 FPS at status 2.
Differences in thermal state, restart history and layout rule out a gain
claim. Restored the normal profile and checked both Home grids.

### Offscreen Android Vulkan replay · 2026-12-31 UTC

The Mac and Android programs now share the recording parser and per-pixel
oracle. Build the baseline before editing the algorithm, then build a
second output after the edit. Use locally built trusted code and the
private recordings from `capture-duo.sh`. To replay a pair of builds
on the same authorized USB device, run from the project root.

```sh
src=gpu/perf/ca_lab
"$src/build-android.sh" build/ca-reference
# Apply the candidate locally before building the other arm.
"$src/build-android.sh" build/ca-candidate
python3 "$src/benchmark.py" build/ca-reference build/ca-candidate \
    build/hl-vulkan-lab 345 11629 918273 4659 --usb "$ANDROID_SERIAL" \
    --rounds 4 >build/ca-device.json
```

The reader uses the foreground trial's device lock. It stages and verifies
the fixtures, executable and SPIR-V in a temporary directory, uses the
Android system Vulkan loader, then removes the directory. It never opens a
display or installs an APK. A driver timestamp pair encloses each dispatched
compute job. The recorded host time includes planning, submission, the
synchronous wait and query retrieval. Both exclude reading the fixture,
counting layer visits and checking the pixels. Idle updates have no GPU
time. The test does not measure Turnip, CA transactions, guest scheduling,
cross-process synchronization or physical presentation.

On V2436A with Adreno 750, each arm passed the complete pixel and rejection
checks. Development used seeds 345, 11629, 918273, 4659, thermal status 0
before each replay, alternating order, six rounds for the first candidate
and four for the others. Each cell shows the reference and candidate GPU
times in µs. Every candidate used the same reference algorithm.

| Candidate | Full p50 | Full p95 | Active update p50 | Active update p95 |
| --- | ---: | ---: | ---: | ---: |
| Single rectangle with row and column exclusion masks | 157.0 → 161.5 | 208.7 → 206.6 | 39.1 → 38.3 | 45.1 → 43.2 |
| Branch around the masks on solid fills | 150.8 → 161.7 | 223.4 → 199.0 | 38.3 → 38.5 | 44.7 → 44.3 |
| Initialize from the first source if it covers the pixel | 153.2 → 161.5 | 202.0 → 228.1 | 37.8 → 39.8 | 45.1 → 44.8 |
| Transpose groups of eight tiles into row writes | 154.5 → 152.7 | 216.8 → 192.1 | 38.3 → 40.2 | 44.1 → 45.6 |
| Restrict row writes to a complete grid | 154.9 → 151.8 | 214.8 → 215.6 | 38.0 → 37.6 | 44.2 → 45.9 |

The first experiment reduced visits to the blend loop on seed 345 from
1,839 to 442 initial layer tiles and from 928 to 114 update layer tiles.
On the seven other Mac recordings, full p50 was flat and p95 went from
324 to 366 µs. The active update median fell from 112 to 101 µs. The
phone results illustrate why reducing iterations or improving the software
rasterizer alone cannot qualify an optimization. No output writes were
removed. Contiguous row writes are only guaranteed on a complete grid,
which motivated the last candidate.

Validation of the complete-grid branch used six alternating rounds on
773421, 20076, 810135 and 533893, with thermal status 0. Both arms
matched both planes on 864 admitted frames each and rejected the other
288 as expected. Median / p95 GPU µs went from 159.2 / 225.9 to
152.8 / 223.1 full and from 39.8 / 46.0 to 40.7 / 47.2 on active
updates. Keep the existing shader. A common binary affected the measured
update distribution despite preserving the original sparse mapping.
The cause of this small difference is uncertain.

### Separate full-grid Vulkan pipeline · 2026-12-31 UTC

To isolate compiler and control-flow changes in sparse updates, a temporary
reader chose a second precompiled compute pipeline only when the tile count
was exactly 64 × 58. Groups of eight exchanged workgroup row and local row
indices. Both builds used the same executable and identical reference SPIR-V
for every other dispatch. Creation of the extra pipeline was outside the
timed region. The Mac reader passed the pixel oracle but its full median
rose from 219 to 331 µs on 345 and 11629. The experiment continued on
hardware to check for a different memory access tradeoff.

Four fresh iOS guest recordings (655357, 997391, 568027 and 110123) gave
33,496,272 distinct frame-pixel comparisons per arm before repetitions,
with 48 expected rejections. Six alternating USB rounds on Adreno 750
at starting thermal status 0 passed every comparison. The full median
improved in 16 of 24 paired runs, the update median in only nine.

| Per arm | Reference p50 / p95 µs | Separate pipeline p50 / p95 µs |
| --- | ---: | ---: |
| Full GPU, 360 samples | 154.69 / 201.09 | 152.16 / 207.92 |
| Active update GPU, 288 samples | 39.56 / 44.98 | 40.37 / 46.27 |
| Full host including wait | 990.91 / 1302.52 | 1016.77 / 1351.56 |
| Active update host including wait | 872.34 / 1168.02 | 899.38 / 1193.81 |

Reject this variant. Sparse timing varied even with an identical shader.
The small changes do not establish a causal effect on sparse execution.
The full tail and synchronous host time failed to improve. Retain the
reference algorithm and the portable reader. Focus future capture on
real ordered draw inputs, transformed texture footprints and producer
timing before any replacement writes to the display.

### Backboardd and SpringBoard · 2026-12-31 UTC

See [capture and replay](CA_TAKEOVER.md#backboardd-capture-and-replay--2026-12-31-utc)
for the procedure and limits. All runs below used the fixed 12-swipe
USB plan, starting on genuine inner grids or cover Home, with Android
display-state overrides. The last page may be Today. The starting page
alone does not identify the direction of every page transition.
A clean foreground run with 075ad957 at thermal status 1 gave 37.10 /
86.34 FPS on inner / cover, with p95 frame intervals of 80.56 / 16.66 ms.
This single run is not a paired estimate of probe overhead.

| Probe | Inner GPU busy / queue ms | Cover GPU busy / queue ms | Inner / cover XR10 stages per swap |
| --- | ---: | ---: | ---: |
| front-a, guest pass and operation records | 13.272 / 24.359 | 6.317 / 0.610 | 4.186 / 1.601 |
| front-b, add queue scopes and Android scheduler samples | 15.427 / 28.047 | 6.200 / 0.594 | 4.190 / 1.603 |
| front-c, Home timings and XR10 shadow, no CPU sampler | 15.221 / 32.545 | 6.259 / 0.560 | 4.281 / 1.610 |

Use `hl_producer.py` and `hl_scopes.py` on raw episodes in build/hl.
Investigate only presentation intervals at least 50 ms long, with the
first observed long stage at enqueue, wholly inside one swipe command,
and paired to consecutive drawn swaps. Bracket by guest submit time
on the same clock used by the observer. Reject incomplete records.
This deliberately selects hitches. It does not estimate average frame cost.

* front-a. On inner, 40 matched intervals had median guest submit gap
  65.632 ms. The median time from the previous submit to the first
  observed canvas encoder was 60.987 ms. First begin through last end
  took 2.648 ms, last end to next submit 0.682 ms. The median part of
  each matched Android interval outside recorded M2V lifetimes was
  48.157 ms. Timestamps in those two domains are never subtracted.
  Both guest streams approached their byte cap. Serial holes excluded
  from timing are retained in the report.
* front-b. In 54 matched inner intervals the pre-canvas median was
  63.553 ms. The union of recorded Metal queue operations on the
  encoding thread inside that interval occupied 0.229 ms, maximum
  1.716 ms. On the separately bounded Android samples SpringBoard's
  main thread accrued a median 53.026 ms of CPU inside a 58.336 ms
  sample span (48 pairs). Runnable delay was 1.429 ms. The encoder
  thread accrued 6.039 ms of CPU (47 pairs), with 433 of 528 samples
  in futex_wait_queue. The sampler itself took 1.080 ms per scan at
  median. These counters are sampled, with accounting boundary error.
  49 of 54 hitches occurred in right-to-left commands. Neither GPU
  backlog nor host CPU starvation alone accounts for these long gaps.
* front-c. Instrument selected SpringBoard methods while forwarding
  every original request. In 59 matched inner gaps, time before the
  first canvas encoder was 62.856 ms at median. The union of measured
  SBIconListView cell visibility updates inside this portion had median
  40.643 ms and p95 65.047 ms. Event delivery overlapped those updates.
  On cover only six long gaps qualified and median recorded visibility
  time there was zero. Do not generalize the inner attribution to cover.
* front-b had 256 of 1,652 inner reloads without a full-canvas scissor,
  concentrated around the dock. Every inner clear had a full scissor.
  The front-c shadow run found no additional reducible render area in
  1,833 tracked inner or 915 cover reloads. Avoid an extra general
  scissor pass on the live path.

### Ordered scissor computation in Vulkan

Start with the exact per-pixel scan as an intentionally simple oracle
candidate. On the first capture, the same scissor often repeated between
adjacent draws. In the second inner capture, 85,711 reload draws had
7,491 distinct rectangles when counted per pass. Preserve every draw
ordinal, factor each rectangle into two one-dimensional masks and use
an XOR sweep at half-open edges. The remaining cost includes dense
output traffic, so store one value per pair of constant-mask bands with
two lookup arrays. A 32-draw plane can have at most 65 bands per axis.
Do not use this representation for texture sampling or color without
separate correctness evidence.

The table reports whole **16-pass** batches in ms. Each batch contains
four passes per panel and load action, stratified by draw count. The
three forms ran first on Mac software Vulkan and then on V2436A
Adreno 750 with iDroid's Turnip, driver ID 18, thermal status 1. Six
permutations per batch, GPU timestamp medians, same shader and executable
for all arms. CPU planning, verification, readback and queue waits are
outside the GPU timestamps.

| Source / seed | Plane pixels checked per run | Direct scan | Dense axis masks | Compact GPU | Compact CPU plan | Output table words |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| front-b / 7853 | 84,881,328 | 204.853 | 30.401 | 0.563 | 0.280 | 665 |
| front-c / 93497 | 68,469,552 | 166.327 | 24.598 | 0.492 | 0.251 | 520 |

Every reconstructed mask matched the independent CPU reference. The
lookup arrays are additional storage. The existing renderer does not
materialize these dense masks. This is a lab result for one operation,
with no measured savings on the live compositor. Keep the compact
representation available for future coverage tests. No change to CA
votes, surface resolution, shader effects, widget policy or queue depth.

A separate Mac holdout of 128 passes from the two subsequent inner
runs (seed 550127) passed all three forms twice, with 735,221,904
plane pixels per run. A synthetic 37-draw edge case exercised the
65-by-65 band bound, zero-width boxes, duplicates and the last pixel.
Truncated, trailing and out-of-bounds inputs all failed closed.

### Visibility and prefetch · 2026-12-31 UTC

In front-d, observe the previous index sets and visibility mode at entry
to the original SpringBoard callback. Record only equality flags, the
requested mode and whether the view was taller than its window. No item
identities are required. The two runs included 2,161 and 2,413 intact
Metal pass records, with no internal serial holes. Both produced 53
matched long intervals. Use the median union time per interval in ms.

| Inner run | Prior submit to first canvas | Cell visibility | Tall list, both sets changed | Tall list, only prefetch changed |
| --- | ---: | ---: | ---: | ---: |
| 345 | 61.356 | 42.506 | 32.611 | 0 |
| 346 | 67.050 | 43.223 | 35.362 | 0 |

The tall shape is consistent with the Today list in previous geometry
observations. It is not a unique view identifier. An unchanged request
filter cannot explain these results. No measured partially visible calls
over 100 µs with both sets and mode unchanged were found. Retain native
visibility and hidden transitions. Equality alone cannot disprove other
invalidations.

An isolated follow-up (front-warm) merged only dropped entries from the
previous visible or prefetched sets that remained explicitly prefetchable
into the native prefetch request. The experiment was armed only on a
partially visible, non-editing tall list on the active inner display with
a nonempty visible set. It forwarded the visible set and mode unchanged.
The temporary source SHA-256 was
`2fea0b84cb5cc33aaf1e79c7b7cc150563160bb3a6045a4e348e83a22e862f90`.
The private experiment directory retains the exact diff and APK identity.
Exhaustive three-cell set checks covered 4,104 valid transitions.

Reject the candidate. Only one recorded callback of at least 100 µs
expanded prefetch in the first run and none did in the second. Both runs
had 56 matched long intervals. Median cell visibility time inside the
pre-canvas gaps was 43.654 / 40.277 ms. The observed 33.57 / 37.60 FPS
at thermal status 2 cannot be compared causally with 36.36 / 38.26 FPS
at status 1. Final layout checks passed, but the endpoint screenshots
were taken at different times and were not pixel-identical. No warm
policy is included. Future investigation should separate view creation,
layout and widget scene work within a genuine change in visible indices.

### Matched Home transitions on the fitted Duo · 2026-12-31 UTC

The starting Home screen confounds panel and destination. The two icon
pages are both visible on the book. Its next page is Today or App Library.
Separate those transitions and vertical scrolling before ranking policies.
On USB with the installed 075ad957 build, use four round trips per row.
The following plans use the percentages accepted by app-drag.sh.

| Route | Start | First 850 ms swipe | Axis |
| --- | --- | --- | --- |
| Icon pages | Cover Home | 82/18/74 | horizontal |
| App Library | Cover page 2 / inner grids | 82/18/74 or 66/34/74 | horizontal |
| Today | Cover Home / inner grids | 18/82/74 or 34/66/74 | horizontal |
| Today scroll | Today at the top | 68/30/50 or 68/30/25 | vertical |

Reverse the first two percentages to return. Check the destinations with
separate one-way gestures and verify the two-page layout. The device was
physically closed. Android's temporary open state selected the inner display.
These measurements do not test hinge motion. For each command use only
the half-open swipe_begin to swipe_end interval from the monotonic helper.
Require overlapping SurfaceFlinger snapshots. Count distinct presentations
of new buffers divided by total command time, including startup. Count gaps
only within the same command. This denominator differs from window_fps.

| Clean run, thermal status 0 | FPS | p95 gap ms | Gaps ≥50 ms |
| --- | ---: | ---: | ---: |
| Cover icons | 101.02 | 16.67 | 1 |
| Cover Library | 99.20 | 16.66 | 4 |
| Inner Library | 76.74 | 16.67 | 1 |
| Cover Today | 80.58 | 19.44 | 4 |
| Inner Today | 32.50 | 50.02 | 41 |
| Cover scroll | 58.39 | 41.66 | 14 |
| Inner scroll | 52.91 | 33.35 | 5 |

Repeat with the baseline trace profile, thermal status 1. Use hl_metrics.gpu
on complete swap intervals across the input window. For GPU coverage, clip
the union of calibrated M2V buffer spans to the eight commands. Use consecutive
drawn swaps within commands to locate adjacent guest submissions by ID.
The table reports medians for submit gap and scheduled-to-start queue time.
The latter overlaps GPU work. All durations are ms.

| Trace route | GPU work / swap | XR10 stages / swap | XR10 reload ms / swap | Queue | Submit gap | GPU coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cover icons | 6.13 | 1.60 | 1.56 | 0.68 | 8.49 | 58.3% |
| Cover Library | 7.03 | 4.41 | 3.06 | 3.09 | 8.81 | 66.1% |
| Inner Library | 13.24 | 5.13 | 6.20 | 62.89 | 12.61 | 90.3% |
| Cover Today | 11.60 | 7.28 | 4.38 | 27.02 | 11.84 | 80.4% |
| Inner Today | 12.84 | 3.51 | 5.63 | 9.55 | 36.53 | 44.0% |
| Cover scroll | 13.59 | 8.56 | 4.53 | 18.30 | 13.52 | 77.2% |
| Inner scroll | 19.47 | 9.08 | 10.60 | 44.77 | 15.66 | 87.0% |

Of 43 inner Today presentation gaps ≥50 ms during traced swipes, 32 already
had that gap at enqueue with consecutive IDs. In these 32 intervals the
median guest submit gap was 62.45 ms and median GPU coverage was 21.9%.
Seven more first crossed the threshold at send and four at presentation.
The same panel and resolution fed Library much more regularly. Prioritize
visibility and scene work before the first canvas encoder on Today entry
and exit. Reanalysis of the 106 earlier front-d intervals found 4,150 ms of
tall-list callbacks in 4,312 ms of cell callbacks, taking unions per interval.
The shape alone cannot establish scene identity.

Inner vertical scrolling sustains a different workload. Of 1,706 XR10
reload passes with memoryless attachments, 1,565 already marked all such
slots for final discard. Those passes still cost 7.29 ms per swap. Separate
persistent target dependencies, effect draws and stalls before considering
more discard rules. Keep the native widget lifecycle. Each route has one
sequence per profile. Trace overhead and thermals preclude treating a
difference between profiles as a speedup. No policy was changed.

### Clipped Today cells on the book · 2026-12-31 UTC

For the original 36.53 ms median (guest swaps 4308 and 4309 of 213
in-command pairs), Android enqueues were 36.523 ms apart. The first
host finish was at +2.844 ms. Recorded GPU spans covered 10.679 ms of
the interval, ending at +12.47 ms. There were 24.05 ms without recorded
app GPU work before the next enqueue. The trace does not contain
SpringBoard method timings. GPU time and guest time can overlap.

Collect tasks-home and run `python3 gpu/perf/hl_scopes.py --all-swipes DIR`.
Use two independent clocks, joining by swap ID. The means of the three
guest segments add, with Home time a subset of the first segment. A new
36.446 ms interval (1600 to 1601) split into 32.714 ms before the first
canvas, 2.981 ms from first begin to last end and 0.751 ms to submit.
Visibility calls covered 22.592 ms of that first interval. These are
elapsed spans, including scheduling and waits, not exclusive CPU costs.

An additional local geometry trace logged session-local weak view IDs,
pre/post index sets, ancestors in window coordinates and intersections
with clipping ancestors. In the 844 × 951 window, the 430 pt Today list
at x = −426 extended to +4. The clipping wrapper at −422 was 422 × 831.
Actual visible width was zero. A request for 0x888888888 set indices
3, 7, …, 35. These are nine grid slots in one column, not nine widgets.
An observed hide followed by reactivation there cost 57.9 ms for the
reactivation alone.

The larger cost came from the two projections alternating even away
from the edge. In one four-round-trip run, the same Today list had 317
set changes in 320 calls. There were 158 column-to-row replacements at
the same position. The column suffixes were 0x888888888, 0xccccccccc,
0xeeeeeeeee and 0xfffffffff. Today restored 0xfffffff (seven full rows)
at the top of the list. The list and the clip did not move between
these calls. On cover, 3 of 1,389 calls changed masks at a fixed
position. The screen-size effect alone cannot account for this difference.

| Diagnostic inner Today, 8 swipes | Pairs | Pre-canvas | Of which visibility | Canvas span | Tail | Submit gap | FPS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Unmodified requests | 154 | 41.83 | 28.90 | 2.36 | 1.31 | 45.49 | 24.09 |
| Recognize prior exact mask during paging | 243 | 23.81 | 11.93 | 3.62 | 1.30 | 28.72 | 35.87 |
| Recognize grid extent during partial overlap | 399 | 13.57 | 1.36 | 2.91 | 1.10 | 17.58 | 55.33 |

Reject the exact-mask prototype. It missed retries, and a blank Calendar
was observed on reopen until another page movement. Causation is unknown.
The extent prototype was a discovery run. It still had very slow first
gestures. Its median scheduled-to-GPU interval grew from 8.80 to 32.64 ms.
The control and first prototype ran at thermal status 0, the last at 1.
Do not infer input latency or general GPU savings from the higher FPS.

The guarded top-of-list version additionally checked every index in
each proposed suffix. With normal libraries the four-round-trip / three-
round-trip results were 60.55 / 60.40 FPS vs 24.99 / 25.10 in an unmodified
run. P95 presentation gaps were 30.56 / 30.56 vs 83.34 / 75.01 ms.
First commands were still slow. Battery thermal status was 1 vs 0.
After a switch, the calendar on the right disappeared on the next
transition into Today and an icon on the second page was missing on
return. Reject this build regardless of timing. See the separate
handoff controls above.

For vertical scroll, classify reloads by memoryless colour slots, the
final discard mask and interruptions. Only count complete swap intervals.
A pass duration includes all draws, dependencies and possible stalls.

| Diagnostic | Swaps | GPU busy | XR10 reload | All scratch colours discarded | No scratch colour | Interrupted |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Unmodified | 295 | 19.90 | 10.87 | 8.03 | 1.75 | 1.09 |
| Exact mask | 251 | 21.53 | 11.58 | 9.33 | 1.73 | 0.51 |
| Grid extent | 231 | 22.16 | 11.97 | 9.28 | 1.93 | 0.76 |

All three shadow render-area runs measured zero additional removable
pixels (2,543 / 2,203 / 2,077 reloads over the full traces). The common
case has a persistent target and already discards scratch. In the first
trace 881 such reloads with an unambiguous binding chain cost 48.6%
of total reload time. Binding chains alone cannot prove a shader's
read footprint. Do not drop a persistent load, disable a filter or
force render-pass fusion based on those counters.

### Resolve the visibility rectangle before SpringBoard picks grid cells

A bounded call-stack sample disturbed one diagnostic run enough to lose
the presentation window. Reject the timing. A separate lab build marked
dynamic scope entry and exit for the typed methods observed on 24B91034.
On horizontal reveal, SBFolderView's column update and the Today controller's
row update issued the two projections. In a vertical run, 175 changes
occurred inside the row update and 169 outside it. The latter need not
be nested in the column update. A direct trace of the visible rectangle
returned for the list identified the geometry error on both axes.

| List origin in window | Original local rect x/y/w/h | Physical clip w/h | Action |
| --- | --- | --- | --- |
| −426, 0 | 426 / 0 / 4 / 951 | 0 / 831 | Empty, native hidden transition |
| −423.5, 0 | 423.5 / 0 / 6.5 / 951 | 2.5 / 831 | Include the nested scroll viewport's rows |
| −4, −74 | 4 / 74 / 426 / 951 | 422 / 831 | Bound to the 422 × 831 viewport in list space |

The 4 pt overhang belongs to the centered 430 pt phone grid. The 120 pt
difference in heights belongs to the stationary dock. Do not resize the
list or change the projection of touches. While some part of Today is
onscreen, use its own viewport width to make the same rows eligible even
during a horizontal reveal. The wrapper still clips the actual pixels.
An offscreen page has no visible columns. Leave the edit path, other
folders, reserved pages and the cover to the original implementation.
There is no per-cell hook, retained scene, learned mask, or dependency on
a count of widgets in this version.

The geometry probe (normal cell callbacks, lab library) recorded 310
adjacent horizontal swap pairs. Mean pre-canvas / canvas / tail were
12.69 / 2.78 / 1.07 ms including 0.46 ms of pre-canvas visibility work.
At x = −426 the list was now hidden. It still alternated seven and eight
complete rows during motion. A count of changed indices is a poor cost
model when the expensive backing views span multiple cells.

**Rejected extension to vertical scrolling.** During vertical-only gestures
the established 951 pt projection sometimes counted rows below the dock.
Bounding it to 831 pt also when the wrapper was at rest reduced mean
pre-canvas visibility occupancy from 8.48 to 3.86 ms, and measured XR10
reload time from 13.00 to 11.05 ms in consecutive lab runs at thermal
status 1. The diagnostic hooks did different amounts of work. The change
did not eliminate any stage family. Counts of presentation gaps ≥50 ms
increased from 16 to 20. Normal builds gave 31.70 FPS versus 34.43 FPS
in the original control. Restore the original calculation for the fully
docked viewport. Do not present the lab timing as a GPU speedup.

Another unmodified 075ad957 run, and runs with the earlier geometry-only
versions, showed the desktop rotated and overlapping on return from cover
Home. The Android display remained at rotation zero. Discard the failed
handoffs, keeping their pre-fold metrics for diagnosis. A blank grid and
an incorrect orientation are separate failures.

### Clean geometry retest on USB

Run the 075ad957 payload and then the bounded rectangle with the same
Android classes, Turnip, GPU libraries, cover and book canvases. The
additional guard for a stationary, centered right grid only widens an
already visible full-height rectangle. No cell or widget hooks. Two
other builds tried an extra settled orientation notification and an
earlier asynchronous notification at hinge change. Both still rotated
Home on reopen. Remove both experiments.

From the two-page grid, swipe at y=74%, x=34→66% and back four times.
From Today, scroll at x=25%, y=68→30% and back four times. Repeat the
first test for three round trips. On cover Home use x=18→82% and back
twice. Use 850 ms gestures and strict overlapping SurfaceFlinger
snapshots. Run `python3 gpu/perf/hl_producer.py --present-only DIR ...`
on the recorded directories. The first presentation is relative to the
command start, not a measurement of touch latency. Compare the complete
windows, including the slow first command. Both builds started each
inner window at Android thermal status 0.

| Route | Control FPS | Geometry FPS | p95 gap ms, control → geometry | ≥50 ms gaps | 1% low FPS |
| --- | ---: | ---: | ---: | ---: | ---: |
| Inner Today, 8 commands | 24.99 | 62.97 | 83.34 → 25.00 | 82 → 3 | 7.74 → 10.17 |
| Inner vertical, 8 commands | 34.43 | 45.39 | 75.01 → 41.67 | 22 → 11 | 5.65 → 12.10 |
| Inner Today, 6 commands | 25.10 | 65.97 | 75.01 → 19.45 | 59 → 1 | 12.00 → 24.00 |
| Cover Today, 4 commands | 65.29 | 63.84 | 27.77 → 24.99 | 3 → 5 | 13.67 → 8.18 |

The cover also ran at thermal status 0. No improvement there. On the
book, first horizontal commands still scored only 41.4 and 46.7 FPS.
The vertical result is a single clean window with a different preceding
swipe history. There is no change to the settled vertical path and no
verified reduction of XR10 reload cost. The screenshot checks caught
the rotated desktop on the first switch from cover Home back to Today
in this build as well. Do not treat these pre-switch results as an
acceptance test. All switches used temporary Android display states
on a physically open device, without mechanical hinge movement.

A second split by the first colour attachment explains why scroll is
expensive even though its initial XR10 pass is faster. Count recorded
render passes in buffers starting between the first and last in-window
swaps. These are pass times, not transferable byte counts or a partition
of the GPU busy union.

| Original lab | Swaps | XR10 clear ms/swap | XR10 reloads/swap | ms/reload | BGRA10XR passes/swap | RGBA16Float passes/swap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Horizontal | 256 | 3.587 | 626/256 = 2.45 | 2.59 | 12.03 | 1.30 |
| Vertical | 295 | 2.488 | 2363/295 = 8.01 | 1.36 | 25.15 | 14.33 |

The extra cost is dominated by returning to the persistent canvas
more often. Smaller intermediate targets also proliferate. On another
vertical recording there were 2,214 reloads in 271 swaps, 11.048 ms per
swap. Measure the actual inter-pass reads before attempting to group
the small intermediates. Moving a backdrop read across an earlier draw
can change its input, even with disjoint final widget rectangles.

`hl_metrics.gpu` now reports the top intervening sizes for unambiguous
binding chains. A single R186x186 lies between the two full-size passes
in 941 chains in the first scroll recording and 778 in the other.
The following full-size reload accounts for 5.839 and 5.590 ms per
swap respectively. These values are subsets of total reload time.
The small pass itself is cheap. Its dimensions do not constrain the
input reads or the work of the following full-size pass.

A third orientation test packaged a consistent pose and hinge in the
same device-state event on fitted portrait panel switches. The local
event sequence check passed but reopening from cover Home after two
Today round trips still rotated the desktop. Revert the kernel and
host-link changes. This leaves the cause of the rotation open.

At this checkpoint the geometry correction was **opt-in** pending the handoff gate.
The checkpoint at b46f3c16 used `IDROID_DUO_TODAY_CLIP=1` to select the
geometry candidate. The current build and rollback instructions follow.

### Keep both scenes upright during the handoff · 2026-12-31 UTC

On V2436A the fitted cover and book both show a portrait picture.
The guest mounts differ by a quarter turn. The previous HID report
copied the active device orientation A to both A0 and A1. During the
switch SpringBoard can have both Home windows in the foreground.

* In a failing run the inner scene was initially 844×951, interface
  orientation 1. After closing, both scenes were active at 89.826 s.
  At 92.629 s the book Home controller and scene both reported 4.
  Its window and root folder measured 951×844. The coordinate space
  and status window stayed 844×951. At 93.418 s the book went into
  the background. On reopening the device returned to 3 but the book
  retained 4. The window transforms did not account for the rotation.
* Removing the guest mounting offset and the host correction broke
  the initial layout. Discard that experiment. Sending A0=1 and A1=3
  on both sides of the transition kept both Home controllers at 1
  through two complete cycles with cover Today swipes.
* Send the shared, settled picture turn in the spare hinge component.
  Derive A0 from that turn and A1 from the next quarter turn. Keep A,
  the hinge angle, touch mapping and presentation unchanged. The
  unaligned and legacy reports have z=0 and retain the original mapping.
  `python3 tests/host/test_duo_pose.py` exercises the actual report code
  with both arrival orders, partial open, four turns and the legacy path.

The clipped Today query is built into the normal guest library.
Rebuild the installer assets before packaging. To isolate it from
the pose correction, build with `IDROID_DUO_TODAY_CLIP=0 scripts/build-apk.sh`.
`python3 tests/host/test_duo_home_layout.py` covers both builds.

### The cost of returning from 186×186

Use `dependencies` for pass timings and `uv` for coordinate evidence.
Run `python3 gpu/perf/duo_uv.py --bridge 186x186 PATH/TO/gpu-host`.
The JSON lines require adjacent passes, matching canvas resource and
hazard IDs, explicit stores, a reload and both bound read edges. IDs
are local to that buffer. Check the per-site descriptor, omitted count
and interrupts before interpreting the observed coordinate extrema.

In a vertical swipe, the intermediate read both XR10 planes with
integer x=49…399 and y=483…833, a 351×351 region. Draw 9 of the next
20-draw reload read the intermediate at normalized u=0.008069…0.991938
and v=0.008055…0.997321 in [50,399)×[484,834). Two sites were omitted.
This rules out replacing the entire chain by a pointwise framebuffer
read. Filtering, address modes, branch coverage and changes to the
background also prevent declaring the old result valid from the
coordinates alone. The scissor of this draw cannot bound the other 19.

Six commands per row, alternating 850 ms vertical drags at x=25%,
y=68%↔30%, Turnip SAFE, USB. Each of the first four rows followed a
guest restart. The repeat followed six horizontal commands. Values are
ms per complete swap interval except the queue median in ms. The 186
column counts time in the following full-size reload, a subset of
reloads. The trace includes GPU work inside those passes. It cannot
isolate a load instruction or certify a bandwidth saving.

| Trace profile | Thermal | Swaps | GPU busy | Clear | Reloads | After 186 | Queue P50 | Full gesture FPS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dependencies | 0 | 249 | 20.943 | 2.533 | 11.358 | 5.487 | 14.203 | 33.30 |
| turnip-gmem | 0 | 254 | 21.942 | 2.433 | 12.384 | 5.209 | 16.272 | 32.96 |
| turnip-sysmem | 1 | 283 | 20.309 | 5.026 | 8.046 | 4.961 | 24.737 | 39.71 |
| turnip-profiled | 1 | 264 | 23.027 | 2.842 | 12.782 | 6.334 | 26.894 | 35.09 |
| turnip-profiled repeat | 0 | 291 | 20.102 | 2.457 | 11.115 | 5.401 | 18.557 | 39.89 |

Keep all three variants diagnostic. GMEM increased cost on passes
without a scratch color. System memory made the initial clear pass more
expensive and the queue longer. Profiled placement still exceeded
budget on repeat. Thermal status and prior work differ. These rows
cannot establish a sustained FPS gain. Even removing all 5.487 ms
after 186×186 from the first row would leave over 15 ms of GPU work.

With the adjacent read probe, two more inner vertical recordings at
`9:uv=auto` yielded 52/103 and 41/80 chains with both sample sites
verified. Of these 93, 88 had no pass interruptions and five had a
producer interruption. All 93 consumers omitted two sites. In all 55
matched draw-5-of-51 cases, integer fetches included x=893…1243 and
y=186…536. The consumer's scissor was [894,1243)×[187,537) and its
normalized u and v extrema were about 0.00807…0.99194 and
0.00806…0.99732. The draw-10-of-13 cases moved with the left column.
The static coordinates on the right do not establish constant pixels.

To reproduce the timing split, apply the same `--bridge` analysis to a
`1:deps` recording. Sum `middle_ns` and `reload_ns` separately for buffers
beginning between the first (inclusive) and last (exclusive) in-window
swaps and divide by the number of complete intervals. Reject incomplete
recordings and unknown durations. Rows containing UV probes omit timings
by returning null. No resource IDs are joined across recordings.

In the 249-interval control, 712 matched intermediates accounted for
0.177 ms per interval and the following passes for 5.487 ms. The 204
draw-5-of-51 bindings alone accounted for 0.055 and 2.151 ms respectively.
The 127 draw-10-of-13 bindings accounted for 0.033 and 0.790 ms.
Reusing only an intermediate leaves its consumer and the other draws.
Do not reorder or skip any of them on the strength of this evidence.

### Handoff and presentation checks

V2436A, USB, physically open throughout. Alternate the two real panels
using temporary Android display states and reset after each run. No
mechanical tests, continuous animation image diff or thermal soak.
Turnip, stock arguments with no UV, timing or placement override for
the following measurements. Count distinct SurfaceFlinger presentations
during the full recorded duration of each 850 ms command. Do not bridge
idle gaps between commands. The baseline was recorded at thermal 0.
The new inner-boot sequence was at 1. These observations describe
different runs and cannot isolate the effect of the pose change.

| Scene | Commands | Baseline FPS | Current FPS | P95 ms, old → new | Gaps ≥50 ms, old → new |
| --- | ---: | ---: | ---: | ---: | ---: |
| Book Today reveal | 8 | 24.99 | 61.74 | 83.34 → 27.78 | 82 → 2 |
| Book Today vertical | 8 | 34.43 | 39.70 | 75.01 → 50.01 | 22 → 17 |
| Book Today repeat | 6 | 25.10 | 65.19 | 75.01 → 22.23 | 59 → 2 |
| Cover Today | 4 | 65.29 | 65.15 | 27.77 → 30.54 | 3 → 3 |

A clean cover boot with the same layout and kernel before the GPU
probe update gave 31.66 FPS for the first four swipes (thermal 1),
74.58 on repeat (0). First expansion showed Today and the first Home
grid. Both grids were intact after two Today cycles. Settings retained
its single and split layouts on switching and returned to Home.

The final APK (d8a61ac3) retained the correct orientation after the
cover swipes. Keep a failed checkpoint in this run. Two seconds after
the next Today-to-grids swipe, Home was between both grids and App
Library. Four expected icon probes failed. At the next inspection
36 seconds later both grids were complete without intervention. The
settling duration and cause are unknown. Repeating the same cover
route at thermal 0 yielded 79.21 FPS and the next two round trips
between Today and both grids passed the original 2 s check.

The final APK also passed another unfold, a third round trip, an
App Library visit, both Settings launches, the cover and book
Settings layouts while the app was active, scrolling, and Home return.
The first Settings process was cold. Command to first new presentation
was 430 ms on that attempt and 121 ms on repeat, whose process state
could not be verified. These include shell overhead. The first new
buffer need not contain a completed Settings frame. No claim of
eliminating the launch delay or the observed late Home transition.

Finally, at thermal 0 on the same warm installation, repeat the three
inner windows above in order. Full-command FPS were 72.41, 42.43 and
71.07. P95 gaps were 16.67, 52.79 and 16.67 ms. Counts at or over
50 ms were 2, 20 and 1. The initial state and cache history still differ
from the old baseline. The book reveal improved consistently. Vertical
scroll still misses budget and the unchanged settled visibility path
has no demonstrated GPU fix. Rechecked the installed APK digest, normal
arguments, cleared display override and both grids at the end.
