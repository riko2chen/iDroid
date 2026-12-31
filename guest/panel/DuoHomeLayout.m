// SPDX-License-Identifier: GPL-3.0-or-later
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <stdlib.h>
#include <string.h>

// SpringBoard 24B91034, observed on the fitted Duo. At 844 x 951 points
// SpringBoard selects a phone grid and a single visible page. Keep the grid,
// the native scroll view, its page state, and its hit testing on both panels.
// The two scenes can coexist. UIScreen.mainScreen can still be the cover.
static BOOL bookSize(CGSize size) {
  return size.width == 844 && size.height == 951;
}

static id readView(id owner, const char *name) {
  return ((id (*)(id, SEL))objc_msgSend)(owner, sel_registerName(name));
}

static BOOL bookController(id controller) {
  UIWindow *window = readView(controller, "homeScreenWindow");
  UIScreen *screen = window.windowScene.screen;
  return screen.scale == 2 && bookSize(screen.bounds.size);
}

static NSUInteger (*originalPortrait)(id, SEL);
static NSUInteger (*originalLandscape)(id, SEL);
static id (*originalSlots)(id, SEL, NSInteger);
static CGRect (*originalListFrame)(UIView *, SEL, CGRect, CGRect, NSUInteger);
static void (*originalLeading)(UIView *, SEL, const void *);
static void (*originalTrailing)(UIView *, SEL, const void *);
static BOOL (*originalScrollDock)(UIView *, SEL);

static NSUInteger portrait(id self, SEL cmd) {
  NSUInteger count = originalPortrait(self, cmd);
  return count == 1 && bookController(self) ? 2 : count;
}

static NSUInteger landscape(id self, SEL cmd) {
  NSUInteger count = originalLandscape(self, cmd);
  return count == 1 && bookController(self) ? 2 : count;
}

static id pageSlots(id self, SEL cmd, NSInteger region) {
  NSIndexSet *slots = originalSlots(self, cmd, region);
  // Only widen the full Home region. A single app or an active gesture
  // can reserve part of the display for a different region.
  if (region == 1 && [slots isKindOfClass:NSIndexSet.class] && slots.count == 1 &&
      slots.firstIndex == 0 && bookController(self))
    return [NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0, 2)];
  return slots;
}

static BOOL uprightBook(UIView *folder) {
  return bookSize(folder.bounds.size);
}

// In book mode SpringBoard reserves space for a side dock. On the fitted
// portrait canvas the dock sits below both pages. Use the list's original
// centered content rect and keep all vertical layout and scrolling intact.
static CGRect listFrame(UIView *folder, SEL cmd, CGRect page, CGRect content, NSUInteger index) {
  CGRect frame = originalListFrame(folder, cmd, page, content, index);
  if (uprightBook(folder) && page.size.width * 2 == folder.bounds.size.width &&
      content.size.width == frame.size.width)
    frame.origin.x = content.origin.x;
  return frame;
}

// Both scrollable end pages must finish above the stationary bottom dock.
// Leave the wrapper's own content offset and any transition transform alone.
static void fitEndPage(UIView *folder, BOOL leading) {
  if (!uprightBook(folder)) return;
  UIView *wrapper = readView(folder, leading ? "leadingCustomViewWrapperView" : "trailingCustomViewWrapperView");
  CGRect bounds = wrapper.bounds;
  if (bounds.size.width * 2 != folder.bounds.size.width) return;
  UIView *dock = readView(folder, "dockView");
  CGFloat height = dock.bounds.size.height;
  if (height <= 0 || height >= folder.bounds.size.height / 2) return;
  CGPoint center = wrapper.center;
  if (leading && center.x == (bounds.size.width + height) / 2)
    center.x = bounds.size.width / 2;
  if (bounds.size.height == folder.bounds.size.height) {
    bounds.size.height -= height;
    center.y -= height / 2;
    wrapper.bounds = bounds;
    wrapper.clipsToBounds = YES;
  }
  wrapper.center = center;
}

static void layoutLeading(UIView *folder, SEL cmd, const void *metrics) {
  originalLeading(folder, cmd, metrics);
  fitEndPage(folder, YES);
}

static void layoutTrailing(UIView *folder, SEL cmd, const void *metrics) {
  originalTrailing(folder, cmd, metrics);
  fitEndPage(folder, NO);
}

static BOOL scrollDock(UIView *folder, SEL cmd) {
  return uprightBook(folder) ? NO : originalScrollDock(folder, cmd);
}

static Method exact(Class owner, const char *name, const char *encoding) {
  Method m = owner ? class_getInstanceMethod(owner, sel_registerName(name)) : NULL;
  return m && !strcmp(method_getTypeEncoding(m), encoding) ? m : NULL;
}

__attribute__((constructor)) static void installDuoHomeLayout(void) {
  if (!getenv("IDROID_DUAL_PANEL")) return;
  Class home = objc_lookUpClass("SBHomeScreenController");
  Class folder = objc_lookUpClass("SBRootFolderView");
  Method p = exact(home, "_maximumNumberOfVisiblePageSlotsPortrait", "Q16@0:8");
  Method l = exact(home, "_maximumNumberOfVisiblePageSlotsLandscape", "Q16@0:8");
  Method slots = exact(home, "_visiblePageSlotsForHomeScreenRegion:", "@24@0:8q16");
  Method frame = exact(folder, "_iconListFrameForPageRect:contentRect:atIndex:",
      "{CGRect={CGPoint=dd}{CGSize=dd}}88@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16{CGRect={CGPoint=dd}{CGSize=dd}}48Q80");
  Method scroll = exact(folder, "shouldScrollDockDuringTransitionToLeadingCustomView", "B16@0:8");
  Method lead = folder ? class_getInstanceMethod(folder, sel_registerName("_layoutSubviewsForLeadingCustomViewWithMetrics:")) : NULL;
  Method trail = folder ? class_getInstanceMethod(folder, sel_registerName("_layoutSubviewsForTrailingCustomViewWithMetrics:")) : NULL;
  // The metrics argument is opaque and only forwarded to the original method.
  static const char prefix[] = "v24@0:8r^{SBRootFolderViewMetrics=";
  if (!p || !l || !slots || !frame || !scroll || !lead || !trail ||
      strcmp(method_getTypeEncoding(lead), method_getTypeEncoding(trail)) ||
      strncmp(method_getTypeEncoding(lead), prefix, sizeof(prefix) - 1) ||
      !exact(home, "homeScreenWindow", "@16@0:8") ||
      !exact(folder, "leadingCustomViewWrapperView", "@16@0:8") ||
      !exact(folder, "trailingCustomViewWrapperView", "@16@0:8") ||
      !exact(folder, "dockView", "@16@0:8")) return;
  originalPortrait = (void *)method_setImplementation(p, (IMP)portrait);
  originalLandscape = (void *)method_setImplementation(l, (IMP)landscape);
  originalSlots = (void *)method_setImplementation(slots, (IMP)pageSlots);
  originalListFrame = (void *)method_setImplementation(frame, (IMP)listFrame);
  originalLeading = (void *)method_setImplementation(lead, (IMP)layoutLeading);
  originalTrailing = (void *)method_setImplementation(trail, (IMP)layoutTrailing);
  originalScrollDock = (void *)method_setImplementation(scroll, (IMP)scrollDock);
}
