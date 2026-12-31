<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# iPhone Duo upstream history

## 2026-12-31 UTC · vivo-duo

The [maintenance merge](https://github.com/riko2chen/iDroid/commit/dea244e46158f8f055a83ad3502a5073374d71a0) takes [tiann/iDroid main at a6891fb5](https://github.com/tiann/iDroid/commit/a6891fb5459465280c9da84c5b7ca67bf68c8f9d)
as its second parent. The first parent is [the previous fork tip](https://github.com/riko2chen/iDroid/commit/0abbabc687298619eefb10bb3b35106c37c9b0d8).
Their common ancestor is `259306a3a433864d3f10e84c115b22fd3a30f779`.
The following dependencies were already present on the fork before the merge.
PR status is a snapshot from GitHub at the time of synchronization.

A follow-up merge took [53622715](https://github.com/tiann/iDroid/commit/5362271542240f0a75f7965ad715a15ee8ffe284)
([#6154](https://github.com/tiann/iDroid/pull/6154)), a translation-only change. The dependency heads below were unchanged.

The [next merge](https://github.com/riko2chen/iDroid/commit/5cd8a72a608be7479339d84bbad7d15c9647198f)
advanced to [main at 6e2bb756](https://github.com/tiann/iDroid/commit/6e2bb756ace58939c8aa035713f8b2bc8fa6af85).
It includes [#6170](https://github.com/tiann/iDroid/pull/6170)
([9c380aa6](https://github.com/tiann/iDroid/commit/9c380aa656a07b1e0d5a5ee5b05faa0b1df419e0)).
On vivo, the earlier build at `2b31f0e9` repeatedly restarted during the first
`launchd` task with `posix_spawn(/sbin/fsck)` returning EACCES. The upstream
fix handles a refused console open in the child's file actions while preserving
errors for other files. Keep this fix in the base when reproducing Duo results.

The [toolchain merge](https://github.com/riko2chen/iDroid/commit/142f73505e6efaad137b61a4abf46a86acf49b34)
takes [main at c3754675](https://github.com/tiann/iDroid/commit/c3754675e06c5048bf496fdeb2d987f20a8e3a00),
including the default NDK r30 transition [#5970](https://github.com/tiann/iDroid/pull/5970).
The four merges bring in 510 mainline commits since the common ancestor. No additional
open PR was imported during this sync. The following adjustments belong to the fork.

| Merged mainline change | Follow-up on vivo-duo | Reproduction notes |
| --- | --- | --- |
| [#5914](https://github.com/tiann/iDroid/pull/5914) · Dynamic Island default | [cd251c87](https://github.com/riko2chen/iDroid/commit/cd251c87b18586cbfa2a7fdb169d676b4251a63e) and [075ad957](https://github.com/riko2chen/iDroid/commit/075ad957d7e8d753440f6b3ea5aa4dacc65e531b) | Preserve the Duo split fallback. Its two live displays can ask for different widths concurrently. The second build separates their metrics. Both local device builds used NDK r29. Only the second includes the r30 default from main. |
| [#5954](https://github.com/tiann/iDroid/pull/5954) · daemon package resolution | [f75c73e9](https://github.com/riko2chen/iDroid/commit/f75c73e9de2c1bd15b32d54e2cabbe5026489186) | ArchiveKit moved from 1.0.0 to 1.0.2. The fork stages the binary on Linux for the self-hosted Mac. Read its URL and checksum from the locked revision. This workflow is specific to the fork. |

The [fork build at f75c73e9](https://github.com/riko2chen/iDroid/actions/runs/52932551088)
passed the self-hosted macOS job and the Linux APK job with NDK r30.
This run did not publish a release. The local device checks in the
[experiment ledger](../gpu/perf/HL.md) identify their own APK and toolchain.

### Open dependencies

| Source and target | Recorded head | Contribution and integration |
| --- | --- | --- |
| [tiann/iDroid#2456](https://github.com/tiann/iDroid/pull/2456) · `tiiime:iphone-duo` → `tiann:main` | [edf9ae8c0861454a086eaaef60b48675cd0c240e](https://github.com/tiiime/iDroid/commit/edf9ae8c0861454a086eaaef60b48675cd0c240e) | Open. Six commits on top of the common ancestor, including the original GPU prerequisites, Duo device, firmware and panel orientation. Imported with history. The current GPU sources and patch series supersede the original standalone prerequisite patches. |
| [tiiime/iDroid#2](https://github.com/tiiime/iDroid/pull/2) · `jeanpfs:duo-fold8-zerocopy` → `tiiime:iphone-duo` | [92dc3b49f5c67147cb363321d334b07c1d5d94a2](https://github.com/jeanpfs/iDroid/commit/92dc3b49f5c67147cb363321d334b07c1d5d94a2) | Open. One commit on top of the recorded #2456 head for Galaxy Z Fold 8 unfolded orientation and locking. Imported with history. This PR targets the contributor's fork. |

Both recorded heads are ancestors of the fork tip. Neither is an ancestor of the synchronized main.
The vivo-specific geometry, panel routing, scheduling experiments and test harness are separate
downstream changes. Keep both PR credits when extracting any dependent changes.

### Adaptation from a branch

[llkongs/iDroid at 5d29b18e4f674720910fa51ffbe298ab891652f5](https://github.com/llkongs/iDroid/commit/5d29b18e4f674720910fa51ffbe298ab891652f5)
(`ref/duo-inner-relay-xiaomi18`) supplied the inner relay routing and ownership test design
adapted in [4bf5f0d8](https://github.com/riko2chen/iDroid/commit/4bf5f0d882b83ee8e04512bf76bf2ea1f694f178).
The source commit is outside the fork's ancestry. Cite the branch and commit directly.
The earlier adaptation retained a per-boot opt-out. Cover GPU routing was added later in `b9036a24`.

### Earlier backports now on main

These changes have their own mainline commits. The merge uses main's integrated versions
and ports the remaining Duo changes on top of them. The rows identify provenance, not
a claim that the old and new patches are byte-identical.

| tiann/iDroid PR | Previous fork commit | Main commit | Scope |
| --- | --- | --- | --- |
| [#5318](https://github.com/tiann/iDroid/pull/5318) | [00b244db](https://github.com/riko2chen/iDroid/commit/00b244db2947e3f31b47a21f36ba5e736a58a016) | [5dbe45e0](https://github.com/tiann/iDroid/commit/5dbe45e0d780b6e2027f61804ce739302540e92c) | Separate present queue |
| [#5328](https://github.com/tiann/iDroid/pull/5328) | [cd260afa](https://github.com/riko2chen/iDroid/commit/cd260afaf4c8c2e095994410db5de1bde7efbfe0) | [ebf44e9a](https://github.com/tiann/iDroid/commit/ebf44e9a19f79a702d26493aa3f17c0e6610f838) | Direct Android buffers and release fences |
| [#5429](https://github.com/tiann/iDroid/pull/5429) | [faf5336e](https://github.com/riko2chen/iDroid/commit/faf5336e3b62d723b524feb6d4c948238f0ee738) | [b83ec608](https://github.com/tiann/iDroid/commit/b83ec60857d118b272eec328550a442eb10dfe1f) | PanVK presentation fallback |
| [#5366](https://github.com/tiann/iDroid/pull/5366) | [3c3bc8d7](https://github.com/riko2chen/iDroid/commit/3c3bc8d7bf6bd437a3792fd29bbe10160cacf55e) | [c265f1a5](https://github.com/tiann/iDroid/commit/c265f1a531ebad1759d4388e0201b9f03177d925) | Pipeline prewarming and compilation limits |
| [#5382](https://github.com/tiann/iDroid/pull/5382) | [3c3bc8d7](https://github.com/riko2chen/iDroid/commit/3c3bc8d7bf6bd437a3792fd29bbe10160cacf55e) | [e8873bad](https://github.com/tiann/iDroid/commit/e8873badb4c71039fdcacac4c420ad703d0c2047) | Bounded runtime caches |
| [#5402](https://github.com/tiann/iDroid/pull/5402) | [3c3bc8d7](https://github.com/riko2chen/iDroid/commit/3c3bc8d7bf6bd437a3792fd29bbe10160cacf55e) | [97075175](https://github.com/tiann/iDroid/commit/97075175fdfde71d14aa6d962f1aac5e7caa6b51) | Background cache preload |
| [#5478](https://github.com/tiann/iDroid/pull/5478) | [3c3bc8d7](https://github.com/riko2chen/iDroid/commit/3c3bc8d7bf6bd437a3792fd29bbe10160cacf55e) | [820e8b52](https://github.com/tiann/iDroid/commit/820e8b520d904efaf17154fd193f9e0668c656df) | Pooled memoryless clears |
| [#5483](https://github.com/tiann/iDroid/pull/5483) | [3c3bc8d7](https://github.com/riko2chen/iDroid/commit/3c3bc8d7bf6bd437a3792fd29bbe10160cacf55e) | [2a34b633](https://github.com/tiann/iDroid/commit/2a34b633d8dbf0f62f3589e597e550987c5de3b5) | Drawable load subset only |
| [#5504](https://github.com/tiann/iDroid/pull/5504) | [3c3bc8d7](https://github.com/riko2chen/iDroid/commit/3c3bc8d7bf6bd437a3792fd29bbe10160cacf55e) | [acbb79d0](https://github.com/tiann/iDroid/commit/acbb79d0b2a7d3ddad5302bbd4bbdb3c1c4cd01c) | Trailing memoryless attachments and shared pipelines |
| [#5763](https://github.com/tiann/iDroid/pull/5763) | [3fcc8b3d](https://github.com/riko2chen/iDroid/commit/3fcc8b3d66d6b9957859e3dbac42f6e7303288a7) | [ef1601e6](https://github.com/tiann/iDroid/commit/ef1601e6c955366032e95c6ef3049f52dfd2fef1) | Panel copy locking |
| [#5785](https://github.com/tiann/iDroid/pull/5785) | [d047b7d8](https://github.com/riko2chen/iDroid/commit/d047b7d8742597885b2c99ed2ed8bc8d62cf5e1b) | [c9464740](https://github.com/tiann/iDroid/commit/c94647406fb2f609c358ba6bf8975f4b82fcdd8d) | Turnip rasterization order |
| [#5802](https://github.com/tiann/iDroid/pull/5802) | [3fe414f7](https://github.com/riko2chen/iDroid/commit/3fe414f7ad3ec43e2f204b34a46469cc625b68cd) | [94db9aaa](https://github.com/tiann/iDroid/commit/94db9aaaf77d9fe9d5be475943e797b01219587c) | Turnip GMEM ordering |
| [#5850](https://github.com/tiann/iDroid/pull/5850) | [086fa374](https://github.com/riko2chen/iDroid/commit/086fa374d0678e41ffc6f233b0b400d42d1e687f) | [62705f51](https://github.com/tiann/iDroid/commit/62705f51829114c9cfebbfad99109f5650e58e4e) | Thread QoS |
| [#5852](https://github.com/tiann/iDroid/pull/5852) | [afd81958](https://github.com/riko2chen/iDroid/commit/afd81958e4e16449f77891d86df9a7e091fcb958) | [053cec82](https://github.com/tiann/iDroid/commit/053cec82cbbd0ae9f9bcbfad2a6660e321b0383b) | Retention of Home icon and widget views |

### Before opening a PR

1. Refresh the two PRs against their **own** base repositories. Record new heads and any
   merge commit in a dated entry. Keep the original hashes, including after a force push.
   For every additional unmerged dependency record the repository, PR number, head and
   base branches, full head SHA, import or adaptation commit, purpose and current status.
2. Check reachability against the intended base. A squash or reimplementation can have
   different ancestry. In that case inspect the actual diff and the corresponding merge.
3. Branch from the intended base, carry only the necessary changes and credit the sources
   in the PR description. When a change still depends on an open PR, state that dependency
   or target its branch. Exclude fork-specific CI and unrelated experiments.

```sh
gh pr view 2456 -R tiann/iDroid --json state,baseRefName,headRefOid,mergeCommit
gh pr view 2 -R tiiime/iDroid --json state,baseRefName,headRefOid,mergeCommit
git fetch upstream main
for head in edf9ae8c0861454a086eaaef60b48675cd0c240e 92dc3b49f5c67147cb363321d334b07c1d5d94a2
do
    git merge-base --is-ancestor "$head" HEAD && echo "$head is in this branch"
    git merge-base --is-ancestor "$head" upstream/main && echo "$head is in main"
done
git diff --stat upstream/main...HEAD
```
