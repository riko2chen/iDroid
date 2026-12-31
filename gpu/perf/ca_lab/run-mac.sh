#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/../../.."
sdk=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
ndk=${ANDROID_NDK_HOME:-${ANDROID_NDK:-"$sdk/ndk/30.0.16248370"}}
vk="$sdk/emulator/lib64/vulkan"
out=build/hl-vulkan-lab
mkdir -p "$out"
ln -sfn "$vk/libvulkan.dylib" "$out/libvulkan.1.dylib"
src=gpu/perf/ca_lab
"$ndk/shader-tools/darwin-x86_64/glslc" "$src/tile.comp" -o "$out/tile.spv"
"$ndk/shader-tools/darwin-x86_64/glslc" "$src/clips.comp" -o "$out/clips.spv"
clang++ -std=c++20 -O3 -Wall -Wextra -Werror -Wno-missing-field-initializers \
    -idirafter "$ndk/toolchains/llvm/prebuilt/darwin-x86_64/sysroot/usr/include" \
    -DLAB_QUARTZCORE -fobjc-arc "$src/compare.cpp" "$src/recording.cpp" "$src/quartz.mm" \
    -framework Foundation -framework QuartzCore -framework CoreGraphics \
    "$vk/libvulkan.dylib" -Wl,-rpath,@executable_path -o "$out/compare"
export VK_DRIVER_FILES="$vk/lvp_icd.json"
export DYLD_LIBRARY_PATH="$PWD/$out:$vk"
if [ "$#" -eq 0 ]; then set -- 345; fi
"$out/compare" "$out/tile.spv" "$@"
