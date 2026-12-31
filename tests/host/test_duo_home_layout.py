# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the production SpringBoard hooks against minimal mock UIKit views."""

import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
UIKIT = r"""
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>

@interface UIScreen : NSObject
@property CGRect bounds;
@property CGFloat scale;
@end

@interface UIWindowScene : NSObject
@property(retain) UIScreen *screen;
@end

@interface UIWindow : NSObject
@property(retain) UIWindowScene *windowScene;
@end

@interface UIView : NSObject
@property CGRect bounds;
@property CGPoint center;
@property BOOL clipsToBounds;
@end
"""

HARNESS = r"""
#import <UIKit/UIKit.h>
#include <assert.h>
#include <string.h>

@implementation UIScreen
@end
@implementation UIWindowScene
@end
@implementation UIWindow
@end
@implementation UIView
@end

@interface SBHomeScreenController : NSObject
@property(retain) UIWindow *homeScreenWindow;
@property(retain) NSIndexSet *slots;
@property NSUInteger maximumSlots;
- (NSUInteger)_maximumNumberOfVisiblePageSlotsPortrait;
- (NSUInteger)_maximumNumberOfVisiblePageSlotsLandscape;
- (id)_visiblePageSlotsForHomeScreenRegion:(NSInteger)region;
@end

@implementation SBHomeScreenController
- (NSUInteger)_maximumNumberOfVisiblePageSlotsPortrait { return self.maximumSlots; }
- (NSUInteger)_maximumNumberOfVisiblePageSlotsLandscape { return self.maximumSlots; }
- (id)_visiblePageSlotsForHomeScreenRegion:(NSInteger)region { return self.slots; }
@end

// The guest supplies an opaque const pointer. Only its tag is relevant here.
struct SBRootFolderViewMetrics { CGRect frame; };

@interface SBRootFolderView : UIView
@property(retain) UIView *leadingCustomViewWrapperView;
@property(retain) UIView *trailingCustomViewWrapperView;
@property(retain) UIView *dockView;
@property CGRect nativeListFrame;
@property NSUInteger leadingCalls;
@property NSUInteger trailingCalls;
- (CGRect)_iconListFrameForPageRect:(CGRect)page contentRect:(CGRect)content atIndex:(NSUInteger)index;
- (void)_layoutSubviewsForLeadingCustomViewWithMetrics:(const struct SBRootFolderViewMetrics *)metrics;
- (void)_layoutSubviewsForTrailingCustomViewWithMetrics:(const struct SBRootFolderViewMetrics *)metrics;
- (BOOL)shouldScrollDockDuringTransitionToLeadingCustomView;
@end

@implementation SBRootFolderView
- (CGRect)_iconListFrameForPageRect:(CGRect)page contentRect:(CGRect)content atIndex:(NSUInteger)index {
  return self.nativeListFrame;
}
- (void)_layoutSubviewsForLeadingCustomViewWithMetrics:(const struct SBRootFolderViewMetrics *)metrics {
  assert(metrics && metrics->frame.size.width == 422);
  self.leadingCalls += 1;
}
- (void)_layoutSubviewsForTrailingCustomViewWithMetrics:(const struct SBRootFolderViewMetrics *)metrics {
  assert(metrics && metrics->frame.size.width == 422);
  self.trailingCalls += 1;
}
- (BOOL)shouldScrollDockDuringTransitionToLeadingCustomView { return YES; }
@end

static void testSlots(BOOL enabled) {
  UIScreen *screen = [UIScreen new];
  UIWindowScene *scene = [UIWindowScene new];
  scene.screen = screen;
  UIWindow *window = [UIWindow new];
  window.windowScene = scene;
  SBHomeScreenController *home = [SBHomeScreenController new];
  home.homeScreenWindow = window;

  NSIndexSet *first = [NSIndexSet indexSetWithIndex:0];
  NSIndexSet *second = [NSIndexSet indexSetWithIndex:1];
  NSIndexSet *both = [NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0, 2)];
  screen.bounds = CGRectMake(0, 0, 844, 951);
  screen.scale = 2;
  home.slots = first;
  home.maximumSlots = 1;
  assert([home _maximumNumberOfVisiblePageSlotsPortrait] == (enabled ? 2 : 1));
  assert([home _maximumNumberOfVisiblePageSlotsLandscape] == (enabled ? 2 : 1));
  assert([[home _visiblePageSlotsForHomeScreenRegion:1] isEqual:enabled ? both : first]);
  assert([home _visiblePageSlotsForHomeScreenRegion:2] == first);

  home.maximumSlots = 3;
  home.slots = both;
  assert([home _maximumNumberOfVisiblePageSlotsPortrait] == 3);
  assert([home _visiblePageSlotsForHomeScreenRegion:1] == both);
  home.slots = second;
  assert([home _visiblePageSlotsForHomeScreenRegion:1] == second);
  home.slots = nil;
  assert([home _visiblePageSlotsForHomeScreenRegion:1] == nil);

  home.maximumSlots = 1;
  home.slots = first;
  const CGRect fallback[] = {CGRectMake(0, 0, 951, 844), CGRectMake(0, 0, 390, 914)};
  for (unsigned i = 0; i < sizeof(fallback) / sizeof(fallback[0]); ++i) {
    screen.bounds = fallback[i];
    assert([home _maximumNumberOfVisiblePageSlotsPortrait] == 1);
    assert([home _maximumNumberOfVisiblePageSlotsLandscape] == 1);
    assert([home _visiblePageSlotsForHomeScreenRegion:1] == first);
  }
  screen.bounds = CGRectMake(0, 0, 844, 951);
  screen.scale = 3;
  assert([home _maximumNumberOfVisiblePageSlotsPortrait] == 1);
  home.homeScreenWindow = nil;
  assert([home _visiblePageSlotsForHomeScreenRegion:1] == first);
}

static void testListFrame(void) {
  SBRootFolderView *root = [SBRootFolderView new];
  root.bounds = CGRectMake(0, 0, 844, 951);
  CGRect native = CGRectMake(339.5, 9.5, 430, 932);
  CGRect centered = CGRectMake(418, 9.5, 430, 932);
  root.nativeListFrame = native;
  CGRect half = CGRectMake(422, 0, 422, 951);
  CGRect content = CGRectMake(418, 0, 430, 951);
  assert(CGRectEqualToRect([root _iconListFrameForPageRect:half contentRect:content atIndex:101], centered));
  assert(CGRectEqualToRect([root _iconListFrameForPageRect:root.bounds contentRect:content atIndex:101], native));
  content.size.width -= 8;
  assert(CGRectEqualToRect([root _iconListFrameForPageRect:half contentRect:content atIndex:101], native));
  root.bounds = CGRectMake(0, 0, 951, 844);
  content.size.width += 8;
  half.size.width = 475.5;
  assert(CGRectEqualToRect([root _iconListFrameForPageRect:half contentRect:content atIndex:101], native));
}

static void testEndPages(void) {
  SBRootFolderView *root = [SBRootFolderView new];
  root.bounds = CGRectMake(0, 0, 844, 951);
  UIView *today = [UIView new], *library = [UIView new], *dock = [UIView new];
  root.leadingCustomViewWrapperView = today;
  root.trailingCustomViewWrapperView = library;
  root.dockView = dock;
  CGRect full = CGRectMake(0, 0, 422, 951);
  today.bounds = library.bounds = full;
  today.center = CGPointMake(271, 475.5);
  library.center = CGPointMake(1477, 475.5);
  struct SBRootFolderViewMetrics metrics = { .frame = full };

  assert(![root shouldScrollDockDuringTransitionToLeadingCustomView]);
  [root _layoutSubviewsForLeadingCustomViewWithMetrics:&metrics];
  assert(CGRectEqualToRect(today.bounds, full) && !today.clipsToBounds);
  dock.bounds = CGRectMake(0, 0, 844, 120);
  [root _layoutSubviewsForLeadingCustomViewWithMetrics:&metrics];
  [root _layoutSubviewsForTrailingCustomViewWithMetrics:&metrics];
  CGRect clipped = CGRectMake(0, 0, 422, 831);
  assert(CGRectEqualToRect(today.bounds, clipped) && today.clipsToBounds);
  assert(CGRectEqualToRect(library.bounds, clipped) && library.clipsToBounds);
  assert(CGPointEqualToPoint(today.center, CGPointMake(211, 415.5)));
  assert(CGPointEqualToPoint(library.center, CGPointMake(1477, 415.5)));
  [root _layoutSubviewsForLeadingCustomViewWithMetrics:&metrics];
  assert(CGRectEqualToRect(today.bounds, clipped));
  assert(CGPointEqualToPoint(today.center, CGPointMake(211, 415.5)));
  assert(root.leadingCalls == 3 && root.trailingCalls == 1);

  root.bounds = CGRectMake(0, 0, 390, 914);
  library.bounds = CGRectMake(0, 0, 390, 914);
  library.clipsToBounds = NO;
  assert([root shouldScrollDockDuringTransitionToLeadingCustomView]);
  [root _layoutSubviewsForTrailingCustomViewWithMetrics:&metrics];
  assert(library.bounds.size.height == 914 && !library.clipsToBounds);
}

int main(int argc, char **argv) {
  @autoreleasepool {
    assert(argc == 2);
    if (!strcmp(argv[1], "slots")) testSlots(YES);
    else if (!strcmp(argv[1], "disabled")) testSlots(NO);
    else if (!strcmp(argv[1], "list")) testListFrame();
    else if (!strcmp(argv[1], "end-pages")) testEndPages();
    else return 1;
  }
  return 0;
}
"""


@unittest.skipUnless(
    platform.system() == "Darwin" and platform.machine() == "arm64" and shutil.which("xcrun"),
    "requires the Apple Silicon macOS Objective-C ABI and Xcode toolchain",
)
class DuoHomeLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        directory = Path(temp.name)
        (directory / "UIKit").mkdir()
        (directory / "UIKit" / "UIKit.h").write_text(UIKIT)
        harness = directory / "harness.m"
        harness.write_text(HARNESS)
        cls.executable = directory / "duo-home-test"
        process = subprocess.run(
            ["xcrun", "clang", "-Wall", "-Werror", "-I", str(directory),
             "-framework", "Foundation", "-framework", "CoreGraphics",
             str(harness), str(ROOT / "guest/panel/DuoHomeLayout.m"),
             "-o", str(cls.executable)],
            capture_output=True, text=True, timeout=30,
        )
        if process.returncode:
            raise RuntimeError(process.stderr)

    def run_case(self, case, enabled=True):
        environment = os.environ.copy()
        if enabled:
            environment["IDROID_DUAL_PANEL"] = "1"
        else:
            environment.pop("IDROID_DUAL_PANEL", None)
        process = subprocess.run(
            [str(self.executable), case], env=environment,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(process.returncode, 0, process.stderr)

    def test_only_full_home_on_upright_fitted_inner_screen_expands_slots(self):
        self.run_case("slots")

    def test_non_duo_mode_uses_native_slots(self):
        self.run_case("disabled", enabled=False)

    def test_only_half_page_list_origin_is_centered(self):
        self.run_case("list")

    def test_today_and_library_fit_above_dock(self):
        self.run_case("end-pages")


if __name__ == "__main__":
    unittest.main()
