// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <dlfcn.h>
#include <vulkan/vulkan.h>

#include <cstdlib>
#include <filesystem>
#include <stdexcept>
#include <string>

namespace lab {

inline PFN_vkGetInstanceProcAddr open_android_vulkan(const char* turnip) {
  std::string loader = "libvulkan.so";
  if (turnip) {
    std::string directory = std::filesystem::absolute(turnip).string();
    if (directory.back() != '/') directory += '/';
    if (setenv("IDROID_VULKAN_DRIVER_DIR", directory.c_str(), 1) ||
        setenv("IDROID_VULKAN_HOOK_DIR", directory.c_str(), 1) ||
        setenv("IDROID_VULKAN_DRIVER_NAME", "libvulkan_freedreno.so", 1))
      throw std::runtime_error("failed to configure the iDroid Vulkan shim");
    loader = directory + "libidroid_vulkan.so";
  }
  // Keep the selected loader resident for the lifetime of the Vulkan handles.
  void* library = dlopen(loader.c_str(), RTLD_NOW | RTLD_LOCAL);
  if (!library) throw std::runtime_error(loader + ": " + dlerror());
  auto get = reinterpret_cast<PFN_vkGetInstanceProcAddr>(dlsym(library, "vkGetInstanceProcAddr"));
  if (!get) throw std::runtime_error(loader + ": missing vkGetInstanceProcAddr");
  return get;
}

template<class Fn, class GetProc, class Handle>
Fn load_vk(GetProc get, Handle handle, const char* name) {
  auto fn = reinterpret_cast<Fn>(get(handle, name));
  if (!fn) throw std::runtime_error(std::string("Vulkan loader is missing ") + name);
  return fn;
}

}  // namespace lab
