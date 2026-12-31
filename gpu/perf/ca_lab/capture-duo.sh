#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Run only our isolated fixture, beside a provisioned Duo app. No APK install.
set -euo pipefail
cd "$(dirname "$0")/../../.."
seed=${1:-345}
[[ $seed =~ ^[1-9][0-9]{0,8}$ ]] || { echo "expected a positive seed of up to nine digits" >&2; exit 2; }
out=build/hl-vulkan-lab
mkdir -p "$out"
test -x build/android/ikernel || { echo "build ikernel with scripts/build.sh" >&2; exit 1; }
xcrun -sdk iphoneos clang++ -arch arm64e -miphoneos-version-min=27.0 -O2 -std=c++20 \
    -fobjc-arc -Wall -Wextra -Werror -DLAB_GUEST -framework Foundation \
    -framework CoreGraphics -framework QuartzCore gpu/perf/ca_lab/quartz.mm -o "$out/ca-guest"

# Pin all commands, including cleanup, to the same adb target.
serial=$(adb get-serialno)
[[ -n "$serial" && "$serial" != unknown ]] || exit 1
export ANDROID_SERIAL="$serial"
pkg=dev.idroid.panel
files=/data/user/0/$pkg/files
root=$files/duo/root
app() { adb shell -T "run-as $pkg $*"; }
app "test -f $root/sbin/launchd"
scratch=$(app "mktemp -d $files/ca-lab.XXXXXXXX")
[[ $scratch =~ ^/data/user/0/dev\.idroid\.panel/files/ca-lab\.[a-zA-Z0-9]{8}$ ]] || exit 1
guest=/private/var/tmp/${scratch##*/}
partial="$out/${scratch##*/}.partial"
created=false
cleanup() {
    rm -f "$partial"
    if $created; then app "rm -rf $root$guest" || true; fi
    app "rm -rf $scratch" || true
}
trap cleanup EXIT
app "mkdir -m 700 $root$guest"
created=true
app "mkdir $scratch/run"
app "sh -c 'cat >$scratch/ikernel'" < build/android/ikernel
app "sh -c 'cat >$root$guest/fixture'" < "$out/ca-guest"
app "chmod 700 $scratch/ikernel $root$guest/fixture"
app "timeout 25 $scratch/ikernel --root $root --scratch $scratch/run --panel-port 0 --device-model iPhone19,4 $guest/fixture $seed $guest/frames"
adb exec-out run-as "$pkg" cat "$root$guest/frames" >"$partial"
# Keep the last known good recording if transfer or comparison fails.
gpu/perf/ca_lab/run-mac.sh "$seed" "$partial"
mv "$partial" "$out/ca-duo-$seed.bin"
