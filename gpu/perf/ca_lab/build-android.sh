#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the offscreen reader. It loads the selected Android Vulkan loader at runtime.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
out=${1:?expected output directory}
sdk=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
ndk=${ANDROID_NDK_HOME:-${ANDROID_NDK:-"$sdk/ndk/30.0.16248370"}}
case "$(uname -s)" in
    Darwin) host=darwin-x86_64 ;;
    Linux) host=linux-x86_64 ;;
    *) exit 2 ;;
esac
mkdir -p "$out"
"$ndk/shader-tools/$host/glslc" "$src/tile.comp" -o "$out/tile.spv"
"$ndk/shader-tools/$host/glslc" "$src/clips.comp" -o "$out/clips.spv"
"$ndk/toolchains/llvm/prebuilt/$host/bin/aarch64-linux-android29-clang++" \
    -std=c++20 -O3 -Wall -Wextra -Werror -Wno-missing-field-initializers \
    -static-libstdc++ -DLAB_ANDROID "$src/compare.cpp" "$src/recording.cpp" \
    -ldl -o "$out/compare"
