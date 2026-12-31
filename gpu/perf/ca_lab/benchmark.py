#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Alternate two offscreen Vulkan builds against the same private Duo recordings."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median, quantiles
import subprocess


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
        return h.hexdigest()


def replay(build, recording, seed):
    sdk = Path(os.environ.get("ANDROID_HOME", Path.home() / "Library/Android/sdk"))
    vk = sdk / "emulator/lib64/vulkan"
    env = dict(os.environ, IDROID_CA_TIMING="1", VK_DRIVER_FILES=str(vk / "lvp_icd.json"),
               DYLD_LIBRARY_PATH=f"{build.resolve()}:{vk}")
    result = subprocess.run([build / "compare", build / "tile.spv", str(seed), recording],
                            check=True, text=True, stdout=subprocess.PIPE, env=env)
    return result.stdout.splitlines(), None


def checked(lines, seed, build, android):
    # compare validates pixels and unsupported frames before returning success.
    rows = [list(map(int, line.split()[1:])) for line in lines if line.startswith("timing ")]
    expected = [(seed, i) for i in range(48) if i % 8 not in (4, 6)]
    if ([(s, i) for s, i, *_ in rows] != expected or
            not lines[-1].startswith(f"Duo guest seed={seed} checked=36 fallback=12 ")):
        raise ValueError(f"incomplete timing or guest coverage in {build}")
    for _, i, valid, n, plan, run, *gpu in rows:
        if valid != int(i % 16 != 0 and i % 8 not in (5, 7)) or min(n, plan, run) < 0:
            raise ValueError(f"invalid measurement in {build}, frame {i}")
        if len(gpu) != int(android and n > 0) or (gpu and not 0 < gpu[0] <= run):
            raise ValueError(f"invalid GPU timing in {build}, frame {i}")
    return lines[0], rows


def driver_identity(lines, require_turnip):
    found = [line for line in lines if line.startswith("vulkan-driver ")]
    if len(found) > 1:
        raise ValueError("multiple Vulkan driver identities")
    driver = None
    if found:
        _, driver_id, version, description = found[0].split(maxsplit=3)
        driver = (int(driver_id), int(version), description)
    # VkDriverId::VK_DRIVER_ID_MESA_TURNIP from vulkan_core.h.
    if require_turnip and (driver is None or driver[0] != 18):
        raise ValueError("replay did not report Mesa Turnip")
    return driver


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("recordings", type=Path)
    parser.add_argument("seeds", nargs="+", type=int)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--usb", metavar="SERIAL", help="run trusted Android builds via USB ADB")
    parser.add_argument("--turnip", type=Path, metavar="DRIVER_DIR",
                        help="use iDroid's packaged Turnip and shim on both USB arms")
    args = parser.parse_args()
    if args.rounds < 2 or args.rounds % 2 or len(set(args.seeds)) != len(args.seeds):
        parser.error("use a positive even number of rounds and distinct seeds")
    if args.turnip and not args.usb:
        parser.error("--turnip requires --usb")
    if args.usb:
        import usb_replay
        driver_files = tuple(args.turnip / name for name in usb_replay.TURNIP_FILES) if args.turnip else ()
        for path in driver_files:
            if not path.is_file():
                parser.error(f"missing packaged Turnip component: {path}")
        with usb_replay.target(args.usb, driver_files) as run:
            benchmark(args, run, driver_files)
    else:
        benchmark(args, replay)


def benchmark(args, run, driver_files=()):
    arms = [("reference", args.reference), ("candidate", args.candidate)]
    fingerprints = {arm: {f: digest(build / f) for f in ("compare", "tile.spv")}
                    for arm, build in arms}
    fingerprints["recordings"] = {s: digest(args.recordings / f"ca-duo-{s}.bin")
                                  for s in args.seeds}
    if driver_files:
        fingerprints["turnip"] = {path.name: digest(path) for path in driver_files}
    records = []
    devices = set()
    drivers = set()
    for index in range(args.rounds):
        for seed in args.seeds:
            recording = args.recordings / f"ca-duo-{seed}.bin"
            for arm, build in (arms if index % 2 == 0 else reversed(arms)):
                lines, thermal = run(build, recording, seed)
                device, rows = checked(lines, seed, build, bool(args.usb))
                devices.add(device)
                driver = driver_identity(lines, bool(driver_files))
                if driver:
                    drivers.add(driver)
                if len(devices) != 1 or len(drivers) > 1:
                    raise ValueError("Vulkan device changed between replays")
                for _, frame, valid, tiles, plan, submit, *gpu in rows:
                    records.append(dict(arm=arm, round=index, seed=seed, frame=frame,
                                        phase="update" if valid else "full", tiles=tiles,
                                        plan_ns=plan, submit_wait_ns=submit, thermal=thermal,
                                        gpu_ns=gpu[0] if gpu else None))

    summary = {}
    for arm, _ in arms:
        summary[arm] = {}
        for phase in ("full", "update"):
            group = [r for r in records if r["arm"] == arm and r["phase"] == phase]
            active = [r for r in group if r["tiles"]]
            times = [(r["plan_ns"] + r["submit_wait_ns"]) / 1000 for r in active]
            if len(times) < 2:
                raise ValueError(f"insufficient active frames for {arm} {phase}")
            summary[arm][phase] = dict(active=len(active), idle=len(group)-len(active),
                                       p50_us=median(times),
                                       p95_us=quantiles(times, n=20, method="inclusive")[18])
            if args.usb:
                times = [r["gpu_ns"] / 1000 for r in active]
                summary[arm][phase].update(gpu_p50_us=median(times),
                                           gpu_p95_us=quantiles(times, n=20, method="inclusive")[18])
    result = dict(device=devices.pop(), sha256=fingerprints, summary=summary, records=records)
    if drivers:
        driver_id, version, description = drivers.pop()
        result["driver"] = dict(id=driver_id, version=version, description=description)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
