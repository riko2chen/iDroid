# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual swap reply/IOKit ownership and Host hide-epoch negative controls."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
GPU = (ROOT / 'kernel/gpu.cpp').read_text()
IOKIT = (ROOT / 'kernel/iokit.cpp').read_text()
HOST = (ROOT / 'gpu/host/gpu-host.cpp').read_text()


def function(source, signature):
    start = source.index(signature)
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


def kernel_program(iokit):
    return (KERNEL_SETUP + function(GPU, 'gpulink::SwapResult swap_surface(') + KERNEL_END
            + function((ROOT / 'kernel/iokit.h').read_text(), 'constexpr bool inner_frame(')
            + function(iokit, 'bool front_lock(hostlink::Picture* out)')
            + function(iokit, 'void front_unlock()')
            + function(iokit, 'void retire_front()')
            + function(iokit, 'bool shared_front_lock(hostlink::Picture* out)')
            + function(iokit, 'bool present(uint32_t swap_id, uint32_t surface_id,')
            + function(iokit, 'bool present_on(int display,')
            + KERNEL_TESTS)


KERNEL_SETUP = r"""
#include <atomic>
#include <cassert>
#include <cstdint>
#include <functional>
#include <initializer_list>
#include <map>
#include <mutex>
#include <utility>
#include <vector>
#include "kernel/gpu_link.h"
namespace gpulink=idroid::gpulink;
constexpr int32_t kIOReturnUnsupported=-1,kIOReturnBadArgument=-3;
#define logf(...) ((void)0)
bool frame_info_untold(){return false;}
void frame_info_tell(uint32_t,uint64_t,uint64_t){}
constexpr unsigned kSwapWaitMs=100;
static int32_t answer_status=0;
static uint64_t answer_value=0,answer_out1=0;
static unsigned waits=0,hides=0,view_posts=0,scans=0,scanouts=0;
static bool wait_ok=true,hide_ok=true;
static std::function<void()> recovery_probe;
namespace hostlink {
struct Picture { unsigned surface=0,width=2007,height=2853; };
int g_refresh_hz=120;
unsigned resends=0;  // the link's next picture goes to its clients though it is the last one
void changed(bool shown_by_host=false){if(shown_by_host)++resends;else ++scans;}
template<class A,class B> void set_scanout(A,B){++scanouts;}
}
namespace iosurface {
struct Props{};
std::map<unsigned,int> holds;
bool hold(unsigned id,Props*,void** base){++holds[id];*base=nullptr;return true;}
void unhold(unsigned id){assert(holds[id]>0);--holds[id];}
void cpu_reads(unsigned){}
}
namespace gpu {
int32_t display_call(uint32_t op,std::initializer_list<uint64_t> args,uint64_t* out,uint64_t* out1=nullptr){
 assert(args.size()==10 && args.begin()[8]==17 && args.begin()[9]==123456);
 assert(op==gpulink::kSwap);*out=answer_value;if(out1)*out1=answer_out1;return answer_status;
}
bool event_wait(uint64_t,uint64_t,uint32_t){
 ++waits;if(recovery_probe)recovery_probe();return wait_ok;
}
bool present_surface(uint32_t surface,bool* copied=nullptr,uint64_t=0,uint64_t=0,uint32_t=0,uint64_t=0,bool* hidden=nullptr,bool=false){
 if(copied)*copied=false;
 if(hidden)*hidden=false;
 if(surface){++view_posts;return false;}
 ++hides;if(recovery_probe)recovery_probe();return hide_ok;
}
"""
KERNEL_END = r"""
}
struct SwapEvent{uint64_t name,value;};
bool g_duo_inner_relay=false, g_duo_cover_relay=false;
unsigned panel_width(int i){return i ? 2007 : 1398;}
unsigned panel_height(int i){return i ? 2853 : 2034;}
struct Swap { int display=0; uint64_t queued_ns=0; std::vector<SwapEvent> waits{{1,2}},signals{{3,4}}; };
struct Front{ std::mutex lock; unsigned id=0; hostlink::Picture picture; bool retired=false,missed_scan=false; }g_front;
std::atomic<bool> g_front_on_host{false};
std::atomic<uint32_t> shared_front{0};
auto* g_shared_front=&shared_front;
static bool retire_while_mapping=false;
std::atomic<bool> g_host_layer_up{true},g_link_took_over{false};
std::atomic<uint32_t> g_display_surface[2];
int active_display=0;
bool shows(int display){return display==active_display;}
thread_local uint32_t t_front_read=0;
bool prepare_picture(uint32_t,uint32_t surface,hostlink::Picture* picture){
 if(retire_while_mapping)shared_front=0;
 ++iosurface::holds[surface];picture->surface=surface;return true;
}
void wait_failed(uint32_t,const SwapEvent&){}
#define ILOG(...) ((void)0)
"""
KERNEL_TESTS = r"""
int main(){
 using Result=gpulink::SwapResult;
 unsigned cases=0;
 for(unsigned old:{0u,7u,8u}) for(unsigned kind=0;kind<3;++kind)
 for(bool producer_ok:{false,true}) for(bool hidden:{false,true}){
  g_front.id=old;g_front.picture.surface=old;g_front.retired=g_front.missed_scan=false;
  shared_front=old;
  iosurface::holds.clear();if(old)iosurface::holds[old]=1;
  auto pinned=iosurface::holds;if(old!=7)++pinned[7];
  waits=hides=view_posts=scans=scanouts=0;
  g_host_layer_up=false;
  wait_ok=producer_ok;hide_ok=hidden;
  answer_status=kind==0 ? -2 : 0;
  answer_value=kind==0 ? static_cast<uint64_t>(Result::Released) : kind==1 ? 0 : 999;
  unsigned probes=0;
  recovery_probe=[&]{
    ++probes;
    hostlink::Picture picture{};
    const bool exposed=front_lock(&picture);
    if(exposed)front_unlock();
    assert(!exposed && !picture.surface && t_front_read==0 && shared_front==0 &&
           "front must be retired before every recovery RPC");
    assert(iosurface::holds==pinned && "source holds must remain live through recovery RPCs");
    assert(scans==0 && scanouts==0 && view_posts==0);
  };
  Swap swap;
  const bool copied=present(17,7,&swap,true,123456);
  assert(!copied);
  assert(g_front.id==0 && g_front.picture.surface==0 && scans==0 && scanouts==0 &&
         "an unconfirmed source must not become panel scanout");
  assert(waits==1 && hides==1 && probes==2 && view_posts==0);
  for(auto [id,holds]:iosurface::holds){(void)id;assert(holds==0);}
  assert(swap.signals.size()==1);
  recovery_probe={};
  ++cases;
 }
 for(uint64_t value=1;value<=static_cast<uint64_t>(Result::Released);++value){
  answer_status=0;answer_value=value;answer_out1=0;waits=hides=0;
  bool hidden=true;
  assert(gpu::swap_surface(7,0,0,1,2,100,3,4,17,123456,&hidden)==static_cast<Result>(value));
  assert(!hidden && waits==0 && hides==0);
 }
 // Combined kSwap Panel with kPresentHidden marks hidden while keeping hostlink::changed() for panel clients.
 {
  g_front.id=8;g_front.picture.surface=8;g_front.retired=g_front.missed_scan=false;
  g_front_on_host.store(true);
  iosurface::holds.clear();iosurface::holds[8]=1;
  waits=hides=view_posts=scans=scanouts=0;
  answer_status=0;answer_value=static_cast<uint64_t>(Result::Panel);answer_out1=gpulink::kPresentHidden;
  Swap swap;
  bool hidden=false;
  assert(!present_on(0,17,7,&swap,true,123456,&hidden));
  assert(hidden && !g_front_on_host.load() && scans==1 && view_posts==0);
  Swap standby;
  standby.display=1;
  hidden=false;
  assert(!present_on(1,17,9,&standby,true,123456,&hidden));
  assert(!hidden && g_display_surface[1]==9 && g_front.id==7 && scans==1 && view_posts==0);
  // Plain Panel decline (no kPresentHidden) keeps hidden=false and notifies panel link.
  answer_out1=0;
  Swap fallback_swap;
  hidden=true;
  assert(!present(17,7,&fallback_swap,true,123456,&hidden));
  assert(!hidden && !g_front_on_host.load() && scans==2 && view_posts==0);
 }
 answer_status=kIOReturnUnsupported;answer_value=0;answer_out1=0;waits=hides=0;
 assert(gpu::swap_surface(7,0,0,1,2,100,3,4,17,123456,nullptr)==Result::Separate);
 assert(waits==0 && hides==0);
 assert(cases==36);

 // Direct inner scanout keeps both producer synchronization and ownership.
 // Exercise a reused front as well as a new surface, then fold and change size.
 g_duo_inner_relay=true;
 answer_status=0;answer_value=static_cast<uint64_t>(Result::Copied);
 wait_ok=hide_ok=true;
 Swap inner;inner.display=1;
 for(unsigned id:{9u,9u}){
  waits=hides=view_posts=scans=0;
  assert(present(17,id,&inner,true,123456));
  assert(g_front_on_host && g_front.id==id && iosurface::holds[id]==1);
  assert(!waits && !view_posts && !scans && !hides);
 }
 for(bool mismatch:{false,true}){
  Swap fallback;fallback.display=mismatch?1:0;
  if(mismatch)g_front.picture.width=1398;
  g_front_on_host=true;
  g_host_layer_up=true;
  waits=hides=view_posts=scans=0;
  assert(!present(17,9,&fallback,true,123456));
  assert(!g_front_on_host && waits==1 && hides==1 && view_posts==0 && scans==1);
  assert(iosurface::holds[9]==1 && fallback.signals.size()==1);
 }
 // Only relay the exact cover geometry. A stale inner-sized image on
 // a fold stays on the panel link.
 g_duo_cover_relay=true;
 Swap cover;
 waits=hides=view_posts=scans=0;
 assert(!present(17,9,&cover,true,123456));
 assert(!g_front_on_host && waits==1 && scans==1);
 g_front.picture.width=1398;g_front.picture.height=2034;
 waits=hides=view_posts=scans=0;
 assert(present(17,9,&cover,true,123456));
 assert(g_front_on_host && !waits && !view_posts && !scans && !hides);
 assert(iosurface::holds[9]==1);
 // When a separate GPU present is refused the link must publish the frame.
 g_front_on_host=true;
 waits=hides=view_posts=scans=0;
 assert(!present(17,10,&inner,false,123456));
 assert(waits==1 && hides==1 && view_posts==1 && scans==1 && !g_front_on_host);
 assert(iosurface::holds[9]==0 && iosurface::holds[10]==1);
 g_duo_inner_relay=g_duo_cover_relay=false;
 // A split panel maps its own copy of the front and drops that hold on
 // unlock, including when the compositor retires it during the mapping.
 retire_front();
 hostlink::Picture picture{};
 assert(!shared_front_lock(&picture));
 present(17,9);
 assert(shared_front==9 && iosurface::holds[9]==1);
 assert(shared_front_lock(&picture) && picture.surface==9 && iosurface::holds[9]==2);
 front_unlock();
 assert(iosurface::holds[9]==1);
 retire_while_mapping=true;
 assert(!shared_front_lock(&picture) && !t_front_read && iosurface::holds[9]==1);
 retire_while_mapping=false;
 // A screenshot reader attaches after the GPU has already shown the frame.
 // Its first read must work without the compositor sending a fallback frame.
 for(auto result:{Result::Held,Result::Copied,Result::Released}){
  Swap swap;
  answer_status=0;answer_value=static_cast<uint64_t>(result);
  const auto before=scans;
  present(17,7,&swap,true,123456);
  assert(g_front_on_host && scans==before && "direct display must not request an ordinary copy");
  assert(shared_front_lock(&picture) && picture.surface==7 && "host-presented screenshot missing");
  retire_front();
  assert(iosurface::holds[7]==1 && "screenshot reader keeps its own mapping");
  front_unlock();
  assert(!shared_front_lock(&picture) && iosurface::holds[7]==0);
 }
}
"""
HOST_SETUP = r"""
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <mutex>
#include "kernel/gpu_link.h"
namespace gpulink=idroid::gpulink;
constexpr int32_t kIOReturnUnsupported=-1,kIOReturnSuccess=0;
constexpr unsigned kHiddenPresentWaitMs=100,kHiddenSteadyWaitMs=500;
static unsigned posts=0,shows=0;
struct FrameTrace{uint32_t swap = 0;};
struct PresentStage{
 explicit PresentStage(FrameTrace*){}
 void locked(){}
 uint64_t posted(uint64_t n){return n;}
};
struct DisplayColorState{};
struct Out{
 bool visible=true;
 bool keep_hidden=false;
 int64_t last_wait_ms=0;
 void hide(){visible=false;}
 bool showing(){return visible;}
 bool wait_until_showing(std::chrono::milliseconds d,bool* still_hidden=nullptr){
  last_wait_ms=d.count();
  if(keep_hidden){if(still_hidden)*still_hidden=true;return false;}
  if(still_hidden)*still_hidden=false;
  visible=true;return true;
 }
 uint64_t display_period_ns(){return 8333333;}
 void note_presented(uint32_t swap,uint64_t target,const DisplayColorState& = {}){assert(swap==17 && target==123456);++shows;}
};
int64_t display_clamp_period_ns(int64_t a,uint64_t){return a;}
struct RgfxPresentSurfaceWait;
struct Host{
 Out out;
 Out* display_out_=&out;
 std::mutex present_lock_;
 std::atomic<uint64_t> hide_epoch_{0};
 uint32_t shown_surface_=7,refused_surface_=0;
 DisplayColorState sync_display_color_locked(){return {};}
 void present_none(const char*,uint64_t,FrameTrace*){shown_surface_=0;}
 uint64_t post_present(uint32_t surface){shown_surface_=surface;++posts;return posts;}
"""
HOST_TESTS = r"""
};
int main(){
 Host h;
 const uint64_t old=h.hide_epoch_.load();
 uint64_t copied=0;
 assert(h.present(0,&copied,1,8333333,old,17,123456)==kIOReturnSuccess);
 const unsigned after_hide=posts;
 assert(after_hide==1 && !h.out.visible);
 const auto stale=h.present(7,&copied,1,8333333,old,17,123456);
 assert(stale==kIOReturnUnsupported && posts==after_hide && shows==0 &&
        "pre-hide requests must never re-show the old source");
 assert(h.present(8,&copied,1,8333333,h.hide_epoch_.load(),17,123456)==kIOReturnSuccess);
 assert(posts==after_hide+1 && shows==1);
 // Explicit hidden state reports kPresentHidden; stays at 100 ms unless caller opts in with pace_hidden=true.
 h.out.visible=false; h.out.keep_hidden=true;
 assert(h.present(8,&copied,1,8333333,h.hide_epoch_.load(),17,123456)==kIOReturnUnsupported);
 assert(copied==gpulink::kPresentHidden && h.out.last_wait_ms==kHiddenPresentWaitMs);
 assert(h.present(8,&copied,1,8333333,h.hide_epoch_.load(),17,123456)==kIOReturnUnsupported);
 assert(copied==gpulink::kPresentHidden && h.out.last_wait_ms==kHiddenPresentWaitMs);
 assert(h.present(8,&copied,1,8333333,h.hide_epoch_.load(),17,123456,nullptr,0,nullptr,true)==kIOReturnUnsupported);
 assert(copied==gpulink::kPresentHidden && h.out.last_wait_ms==kHiddenSteadyWaitMs);
 h.out.keep_hidden=false;
 assert(h.present(8,&copied,1,8333333,h.hide_epoch_.load(),17,123456,nullptr,0,nullptr,true)==kIOReturnSuccess);
}
"""


def host_program(source):
    method = function(source, '  int32_t present(uint32_t surface,')
    # Real lifecycle/pacing/publishing prefix, before copy-wait/reporting machinery.
    end = method.index('    const uint64_t seqno = stage.posted(post_present(surface, signal));')
    prefix = method[:end]
    prefix += ('    stage.posted(post_present(surface));\n    (void)since_ns;\n    (void)render_ms;\n'
               '    (void)signal;\n    return kIOReturnSuccess;\n  }\n')
    return HOST_SETUP + prefix + HOST_TESTS


class UnconfirmedSwap(unittest.TestCase):
    def run_fixture(self, code, negative=None):
        with tempfile.TemporaryDirectory() as temporary:
            binary = str(Path(temporary) / 'swap-ownership')
            subprocess.run([os.environ.get('CXX', 'c++'), '-x', 'c++', '-std=c++17',
                            '-O1', '-g', '-UNDEBUG', '-pthread', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
                            '-I', str(ROOT), '-', '-o', binary], input=code, text=True,
                           check=True, timeout=90)
            result = subprocess.run([binary], text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=15)
            if negative:
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(negative, result.stdout)
            else:
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_lost_missing_invalid_reply_never_exposes_source(self):
        self.run_fixture(kernel_program(IOKIT))

    def test_ignoring_unconfirmed_result_exposes_source(self):
        needle = '    if (result == Result::Unconfirmed) {'
        self.assertEqual(IOKIT.count(needle), 1)
        self.run_fixture(kernel_program(IOKIT.replace(needle, '    if (false) {', 1)),
                         negative='an unconfirmed source must not become panel scanout')

    def test_recovery_before_front_retirement_is_detected(self):
        original = function(IOKIT, 'bool present(uint32_t swap_id, uint32_t surface_id,')
        calls = '      gpu::event_wait(w.name, w.value, kSwapWaitMs);\n      gpu::present_surface(0);\n'
        self.assertEqual(original.count(calls), 1)
        late = original.replace(calls, '', 1)
        marker = '      uint32_t old;\n'
        self.assertEqual(late.count(marker), 1)
        late = late.replace(marker, calls + marker, 1)
        self.run_fixture(kernel_program(IOKIT.replace(original, late, 1)),
                         negative='front must be retired before every recovery RPC')

    def test_source_unheld_before_recovery_is_detected(self):
        original = function(IOKIT, 'bool present(uint32_t swap_id, uint32_t surface_id,')
        releases = '      if (old) iosurface::unhold(old);\n      if (changed) iosurface::unhold(surface_id);\n'
        self.assertEqual(original.count(releases), 1)
        early = original.replace(releases, '', 1)
        marker = '      gpu::event_wait(w.name, w.value, kSwapWaitMs);\n'
        self.assertEqual(early.count(marker), 1)
        early = early.replace(marker, releases + marker, 1)
        self.run_fixture(kernel_program(IOKIT.replace(original, early, 1)),
                         negative='source holds must remain live through recovery RPCs')

    def test_host_hides_and_rejects_pre_hide_requests(self):
        self.run_fixture(host_program(HOST))

    def test_missing_epoch_check_re_shows_the_old_source(self):
        needle = 'epoch != hide_epoch_.load(std::memory_order_relaxed) || '
        self.assertEqual(HOST.count(needle), 1)
        mutant = HOST.replace(needle, '((void)epoch, false) || ', 1)
        self.run_fixture(host_program(mutant), negative='pre-hide requests must never re-show')


if __name__ == '__main__':
    unittest.main()
