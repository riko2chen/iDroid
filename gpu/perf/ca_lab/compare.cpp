// SPDX-License-Identifier: GPL-3.0-or-later
// Offscreen Vulkan experiment. Never acquires an Android surface.
#include "scene.h"
#include "clips.h"
#include <vulkan/vulkan.h>

#include <fstream>
#include <functional>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string_view>

#if defined(LAB_QUARTZCORE) || defined(LAB_ANDROID)
#include "recording.h"
#endif
#ifdef LAB_ANDROID
#include "vulkan_android.h"
#endif

namespace {
using namespace lab;
void check(bool ok) {
  if (!ok) throw std::runtime_error("invalid fixture or unavailable Vulkan feature");
}
void vk(VkResult r) {
  if (r != VK_SUCCESS) throw std::runtime_error("Vulkan error " + std::to_string(r));
}

// Isolate cases that random motion rarely hits exactly. Check that we
// actually remove work as well as preserving the complete output.
void check_occlusion(Scene& s) {
  Layer bottom{0,0,tile,tile,{38,0,0,128}};
  Layer top{0,0,tile,tile,{0,80,0,255}};
  const Stack original{bottom,top};
  bottom.src[0]++;
  check(plan(s, original, {bottom,top}, true, true) == 0);
  check(plan(s, original, {bottom}, true, true) == 1);
  check(s.tiles[0].rgbPlusOne && s.tiles[0].maskOrAlpha == 128);
  check(plan(s, original, {}, true, true) == 1);
  check(s.tiles[0].rgbPlusOne == 1 + (384u<<20) + (384u<<10) + 384u && s.tiles[0].maskOrAlpha == 0);
  top.src[1]++;
  check(plan(s, original, {bottom,top}, true, true) == 1);
  check(s.tiles[0].rgbPlusOne && s.tiles[0].maskOrAlpha == 255);
  top.src[3] = 254;
  check(plan(s, original, {bottom,top}, true, true) == 1 && s.tiles[0].mask() == 3);
  top.src[3] = 255;
  --top.right;
  check(plan(s, original, {bottom,top}, true, true) == 1 && s.tiles[0].mask() == 3);
  // Partial final tile and the highest layer bit.
  Stack edge(32, {width-1,height-1,width,height,{1,2,3,255}});
  edge.back().x = (cols-1)*tile;
  edge.back().y = (rows-1)*tile;
  check(plan(s, {}, edge, true, true) == 1 && s.tiles[0].rgbPlusOne);
  check(plan(s, edge, edge, false, true) == cols*rows);
  check(s.tiles[cols*rows-1].rgbPlusOne);
  // A single bit alone cannot prove full coverage, even on the last tile.
  edge.back().x++;
  check(plan(s, {}, edge, true, true) == 1 && s.tiles[0].mask() == ~0u);
  edge.assign(1, Layer{width-1,height-1,width,height,{1,2,3,255}});
  check(plan(s, {}, edge, true, true) == 1 && s.tiles[0].mask() == 1);
  Layer extremes{0,0,tile,tile,{-384,-384,-384,255}};
  check(plan(s, {}, {extremes}, true, true) == 1 && s.tiles[0].rgbPlusOne == 1);
}

// Independent scalar oracle. Paint bottom-up in stored code space and compare
// all pixels, including those outside the predicted damage.
void verify(const Scene& s, const Stack& stack, int frame) {
  std::vector<Pixel> image(width*height, Pixel{384,384,384,0});
  for (const Layer& l : stack) {
    for (int y = std::max(0, l.y); y < std::min(height, l.bottom); ++y) {
      for (int x = std::max(0, l.x); x < std::min(width, l.right); ++x) {
        auto& d = image[y*width+x];
        for (int k = 0; k < 4; ++k) {
          const int offset = k == 3 ? 0 : 384;
          int value = 255*l.src[k] + d[k]*(255-l.src[3]) + offset*l.src[3];
          d[k] = std::clamp((value+127)/255, 0, k == 3 ? 255 : 1022);
        }
      }
    }
  }
  for (size_t i = 0; i < image.size(); ++i) {
    auto& p = image[i];
    if (s.rgb[i] != unsigned(p[0]*1048576+p[1]*1024+p[2]) || s.alpha[i] != unsigned(p[3]))
      throw std::runtime_error("mismatch at frame " + std::to_string(frame) +
                               " pixel " + std::to_string(i));
  }
}

template<class Run>
void compare(Scene& s, Run run, unsigned seed) {
  std::mt19937 rng(seed);
  auto make = [&]() -> Layer {
    int x = int(rng()%590)-100, y = int(rng()%550)-100;
    int alpha = int(rng()%256);
    auto channel = [&] { return (int(rng()%1023)-384)*alpha/255; };
    return {x, y, x+int(rng()%220), y+int(rng()%210), {channel(), channel(), channel(), alpha}};
  };
  Stack stack, old;
  for (int i = 0; i < 32; ++i) stack.push_back(make());
  stack[0] = {0,0,width,height,{50,120,180,192}};
  stack[31] = {200,101,width,height,{0,-50,100,112}};
  check(plan(s, old, stack, false, false) < 0);
  check(plan(s, old, Stack(33), true, true) < 0);
  int tiles = 0;
  constexpr int frames = 96;
  for (int i = 0; i < frames; ++i) {
    auto index = [&] { return 1+rng()%(stack.size()-1); };
    switch (i%8) {
      case 1: stack[index()] = make(); break;
      case 2: std::swap(stack[index()], stack[index()]); break;
      case 3: stack.erase(stack.begin()+index()); break;
      case 4: stack.push_back(make()); break;
      case 5: stack[index()].src = make().src; break;
      case 6: for (auto& l : stack) { l.x -= 5; l.right -= 5; } break;
      default: break;
    }
    int n = plan(s, old, stack, i%16 != 0, true);
    check(n >= 0);
    if (i%16 == 0) check(n == cols*rows);
    if (i%8 == 7) check(n == 0);
    if (n) run(n);
    verify(s, stack, i);
    old = stack;
    tiles += n;
  }
  std::cout << "seed=" << seed << " frames=" << frames << " verified_pixels=" << frames*width*height
            << " dispatched_tiles=" << tiles << " full_tiles=" << frames*cols*rows << '\n';
}
}  // namespace

int main(int argc, char** argv) try {
#ifdef LAB_QUARTZCORE
  check(argc == 3 || argc == 4);
#elif defined(LAB_ANDROID)
  const char* turnip = argc == 6 && std::string_view(argv[4]) == "--turnip" ? argv[5] : nullptr;
  if (argc != 4 && (!turnip || !*turnip))
    throw std::runtime_error("usage: compare SHADER SEED RECORDING [--turnip DRIVER_DIR]");
#else
  check(argc == 3);
#endif
  std::ifstream file(argv[1], std::ios::binary | std::ios::ate);
  auto bytes = file.tellg();
  check(bytes > 0 && bytes%4 == 0);
  std::vector<uint32_t> code(bytes/4);
  check(bool(file.seekg(0).read(reinterpret_cast<char*>(code.data()), bytes)));

  VkInstance instance;
  VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
#ifdef LAB_ANDROID
  auto vkGetInstanceProcAddr = open_android_vulkan(turnip);
  auto vkCreateInstance = load_vk<PFN_vkCreateInstance>(vkGetInstanceProcAddr, nullptr, "vkCreateInstance");
  auto enumerateVersion = reinterpret_cast<PFN_vkEnumerateInstanceVersion>(
      vkGetInstanceProcAddr(nullptr, "vkEnumerateInstanceVersion"));
  VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
  app.apiVersion = VK_API_VERSION_1_0;
  if (enumerateVersion) vk(enumerateVersion(&app.apiVersion));
  app.apiVersion = std::min(app.apiVersion, VK_API_VERSION_1_2);
  ci.pApplicationInfo = &app;
#endif
  vk(vkCreateInstance(&ci, nullptr, &instance));
#ifdef LAB_ANDROID
#define INSTANCE_FN(name) const auto name = load_vk<PFN_##name>(vkGetInstanceProcAddr, instance, #name)
  INSTANCE_FN(vkDestroyInstance);
  INSTANCE_FN(vkEnumeratePhysicalDevices);
  INSTANCE_FN(vkGetPhysicalDeviceProperties);
  INSTANCE_FN(vkGetPhysicalDeviceQueueFamilyProperties);
  INSTANCE_FN(vkGetPhysicalDeviceMemoryProperties);
  INSTANCE_FN(vkGetDeviceProcAddr);
  INSTANCE_FN(vkCreateDevice);
#undef INSTANCE_FN
#endif
  uint32_t count = 0;
  vk(vkEnumeratePhysicalDevices(instance, &count, nullptr));
  check(count > 0);
  std::vector<VkPhysicalDevice> devices(count);
  vk(vkEnumeratePhysicalDevices(instance, &count, devices.data()));
  auto physical = devices[0];
  VkPhysicalDeviceProperties properties;
  vkGetPhysicalDeviceProperties(physical, &properties);
  std::cout << properties.deviceName << '\n';
#ifdef LAB_ANDROID
  VkPhysicalDeviceDriverProperties driver{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
  if (app.apiVersion >= VK_API_VERSION_1_1 && properties.apiVersion >= VK_API_VERSION_1_2) {
    auto getProperties2 = load_vk<PFN_vkGetPhysicalDeviceProperties2>(
        vkGetInstanceProcAddr, instance, "vkGetPhysicalDeviceProperties2");
    VkPhysicalDeviceProperties2 properties2{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &driver};
    getProperties2(physical, &properties2);
  }
  // The shim can fall back to the vendor HAL even when its own load succeeds.
  if (turnip && driver.driverID != VK_DRIVER_ID_MESA_TURNIP)
    throw std::runtime_error("expected Mesa Turnip, got Vulkan driver ID " +
                             std::to_string(driver.driverID) + " on " + properties.deviceName);
  if (driver.driverID)
    std::cout << "vulkan-driver " << driver.driverID << ' ' << properties.driverVersion << ' '
              << driver.driverName << ' ' << driver.driverInfo << '\n';
#endif
  vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, nullptr);
  std::vector<VkQueueFamilyProperties> families(count);
  vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, families.data());
  uint32_t family = 0;
  while (family < count && !(families[family].queueFlags & VK_QUEUE_COMPUTE_BIT)) ++family;
  check(family < count);
  float priority = 1;
  VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, nullptr, 0, family, 1, &priority};
  VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, nullptr, 0, 1, &qi};
  VkDevice device;
  vk(vkCreateDevice(physical, &di, nullptr, &device));
#ifdef LAB_ANDROID
#define DEVICE_FN(name) const auto name = load_vk<PFN_##name>(vkGetDeviceProcAddr, device, #name)
  DEVICE_FN(vkAllocateCommandBuffers);
  DEVICE_FN(vkAllocateDescriptorSets);
  DEVICE_FN(vkAllocateMemory);
  DEVICE_FN(vkBeginCommandBuffer);
  DEVICE_FN(vkBindBufferMemory);
  DEVICE_FN(vkCmdBindDescriptorSets);
  DEVICE_FN(vkCmdBindPipeline);
  DEVICE_FN(vkCmdDispatch);
  DEVICE_FN(vkCmdPipelineBarrier);
  DEVICE_FN(vkCmdResetQueryPool);
  DEVICE_FN(vkCmdWriteTimestamp);
  DEVICE_FN(vkCreateBuffer);
  DEVICE_FN(vkCreateCommandPool);
  DEVICE_FN(vkCreateComputePipelines);
  DEVICE_FN(vkCreateDescriptorPool);
  DEVICE_FN(vkCreateDescriptorSetLayout);
  DEVICE_FN(vkCreatePipelineLayout);
  DEVICE_FN(vkCreateQueryPool);
  DEVICE_FN(vkCreateShaderModule);
  DEVICE_FN(vkDestroyBuffer);
  DEVICE_FN(vkDestroyCommandPool);
  DEVICE_FN(vkDestroyDescriptorPool);
  DEVICE_FN(vkDestroyDescriptorSetLayout);
  DEVICE_FN(vkDestroyDevice);
  DEVICE_FN(vkDestroyPipeline);
  DEVICE_FN(vkDestroyPipelineLayout);
  DEVICE_FN(vkDestroyQueryPool);
  DEVICE_FN(vkDestroyShaderModule);
  DEVICE_FN(vkEndCommandBuffer);
  DEVICE_FN(vkFreeMemory);
  DEVICE_FN(vkGetBufferMemoryRequirements);
  DEVICE_FN(vkGetDeviceQueue);
  DEVICE_FN(vkGetQueryPoolResults);
  DEVICE_FN(vkMapMemory);
  DEVICE_FN(vkQueueSubmit);
  DEVICE_FN(vkQueueWaitIdle);
  DEVICE_FN(vkUnmapMemory);
  DEVICE_FN(vkUpdateDescriptorSets);
#undef DEVICE_FN
#endif
  VkQueue queue;
  vkGetDeviceQueue(device, family, 0, &queue);

  bool clips = argc >= 4 && std::string_view(argv[2]) == "clips";
  VkDeviceSize storage = clips ? clipBytes : sizeof(Scene);
  check(storage <= properties.limits.maxStorageBufferRange);
  VkBuffer buffer;
  VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, nullptr, 0, storage,
                        VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, VK_SHARING_MODE_EXCLUSIVE};
  vk(vkCreateBuffer(device, &bi, nullptr, &buffer));
  VkMemoryRequirements req;
  vkGetBufferMemoryRequirements(device, buffer, &req);
  VkPhysicalDeviceMemoryProperties mem;
  vkGetPhysicalDeviceMemoryProperties(physical, &mem);
  constexpr auto flags = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
  unsigned type = 0;
  while (type < mem.memoryTypeCount && (!(req.memoryTypeBits & (1u<<type)) ||
         (mem.memoryTypes[type].propertyFlags & flags) != flags)) ++type;
  check(type < mem.memoryTypeCount);
  VkMemoryAllocateInfo ma{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, nullptr, req.size, type};
  VkDeviceMemory memory;
  vk(vkAllocateMemory(device, &ma, nullptr, &memory));
  vk(vkBindBufferMemory(device, buffer, memory, 0));
  void* mapped;
  vk(vkMapMemory(device, memory, 0, storage, 0, &mapped));


  VkDescriptorSetLayoutBinding binding{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
  VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, nullptr, 0, 1, &binding};
  VkDescriptorSetLayout setLayout;
  vk(vkCreateDescriptorSetLayout(device, &li, nullptr, &setLayout));
  VkPipelineLayoutCreateInfo pli{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, nullptr, 0, 1, &setLayout};
  VkPipelineLayout layout;
  vk(vkCreatePipelineLayout(device, &pli, nullptr, &layout));
  VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, nullptr, 0, code.size()*4, code.data()};
  VkShaderModule module;
  vk(vkCreateShaderModule(device, &mi, nullptr, &module));
  VkComputePipelineCreateInfo pi{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
  pi.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0,
              VK_SHADER_STAGE_COMPUTE_BIT, module, "main", nullptr};
  pi.layout = layout;
  VkPipeline pipeline;
  vk(vkCreateComputePipelines(device, VK_NULL_HANDLE, 1, &pi, nullptr, &pipeline));
  VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
  VkDescriptorPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, nullptr, 0, 1, 1, &size};
  VkDescriptorPool pool;
  vk(vkCreateDescriptorPool(device, &poolInfo, nullptr, &pool));
  VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, nullptr, pool, 1, &setLayout};
  VkDescriptorSet set;
  vk(vkAllocateDescriptorSets(device, &ai, &set));
  VkDescriptorBufferInfo db{buffer, 0, storage};
  VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, nullptr, set, 0, 0, 1,
                             VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, nullptr, &db, nullptr};
  vkUpdateDescriptorSets(device, 1, &write, 0, nullptr);

  VkCommandPool commands;
  VkCommandPoolCreateInfo cp{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, nullptr,
                             VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, family};
  vk(vkCreateCommandPool(device, &cp, nullptr, &commands));
  VkCommandBufferAllocateInfo alloc{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, nullptr, commands,
                                     VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
  VkCommandBuffer cb;
  vk(vkAllocateCommandBuffers(device, &alloc, &cb));
#ifdef LAB_ANDROID
  // Use the driver clock for the compute interval. Keep host submission,
  // visibility to the oracle and synchronous readback outside its endpoints.
  unsigned bits = families[family].timestampValidBits;
  check(bits && bits <= 64 && properties.limits.timestampPeriod > 0 &&
        properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU);
  VkQueryPoolCreateInfo qp{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
  qp.queryType = VK_QUERY_TYPE_TIMESTAMP;
  qp.queryCount = 2;
  VkQueryPool poolTime;
  vk(vkCreateQueryPool(device, &qp, nullptr, &poolTime));
#endif
  auto dispatch = [&](unsigned n) -> uint64_t {
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    vk(vkBeginCommandBuffer(cb, &begin));
    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &set, 0, nullptr);
#ifdef LAB_ANDROID
    vkCmdResetQueryPool(cb, poolTime, 0, 2);
    vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, poolTime, 0);
#endif
    vkCmdDispatch(cb, n, 1, 1);
#ifdef LAB_ANDROID
    vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, poolTime, 1);
#endif
    VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr,
                            VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_HOST_READ_BIT};
    vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                         0, 1, &barrier, 0, nullptr, 0, nullptr);
    vk(vkEndCommandBuffer(cb));
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &cb;
    vk(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    vk(vkQueueWaitIdle(queue));
#ifdef LAB_ANDROID
    uint64_t stamps[2];
    vk(vkGetQueryPoolResults(device, poolTime, 0, 2, sizeof(stamps), stamps, sizeof(uint64_t),
                             VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
    auto ticks = (stamps[1] - stamps[0]) & (UINT64_MAX >> (64 - bits));
    check(ticks > 0);
    return uint64_t(double(properties.limits.timestampPeriod) * ticks + 0.5);
#else
    return 0;
#endif
  };
  if (clips) {
    compareClips(mapped, dispatch, argv[3]);
  } else {
    Scene& scene = *new (mapped) Scene{};
    const unsigned seed = std::stoul(argv[2]);
    check_occlusion(scene);
    compare(scene, dispatch, seed);
#if defined(LAB_QUARTZCORE) || defined(LAB_ANDROID)
    compare_ca(scene, dispatch, seed, argc >= 4 ? argv[3] : nullptr);
#endif
  }
#ifdef LAB_ANDROID
  vkDestroyQueryPool(device, poolTime, nullptr);
#endif
  vkDestroyCommandPool(device, commands, nullptr);
  vkDestroyDescriptorPool(device, pool, nullptr);
  vkDestroyPipeline(device, pipeline, nullptr);
  vkDestroyShaderModule(device, module, nullptr);
  vkDestroyPipelineLayout(device, layout, nullptr);
  vkDestroyDescriptorSetLayout(device, setLayout, nullptr);
  vkUnmapMemory(device, memory);
  vkDestroyBuffer(device, buffer, nullptr);
  vkFreeMemory(device, memory, nullptr);
  vkDestroyDevice(device, nullptr);
  vkDestroyInstance(instance, nullptr);
} catch (const std::exception& e) {
  std::cerr << e.what() << '\n';
  return 1;
}
