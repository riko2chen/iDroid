# Duo rendering experiments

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
