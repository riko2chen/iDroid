// SPDX-License-Identifier: GPL-3.0-or-later
// Lab-only foreground timings. The SB selectors and type checks are the
// runtime interfaces already documented by guest/panel/IconKeeping.m.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static uint64_t stamp(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

static void note(uint64_t kind, uint64_t state, uint64_t begin) {
  uint64_t end = stamp();
  if (end - begin < 100000 || !pthread_main_np()) return;
  int fd = open("/private/var/tmp/idroid-ca-home.bin",
                O_APPEND | O_WRONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
  if (fd < 0) return;
  struct stat st;
  uint64_t row[] = {kind, state, begin, end};
  if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
      st.st_size >= 0 && st.st_size <= (off_t)(4194304 - sizeof row))
    (void)write(fd, row, sizeof row);
  close(fd);
}

// Counterfactual only. An equal request can still trigger required work
// after invalidation. Always forward the original arguments exactly once.
static SEL cellState, visibleSet, prefetchSet;
static BOOL sameSet(id a, id b) {
  return a == b || ([a isKindOfClass:NSIndexSet.class] &&
                    [b isKindOfClass:NSIndexSet.class] && [a isEqualToIndexSet:b]);
}

static void (*cells)(id, SEL, long, id, id);
static void observeCells(UIView *obj, SEL cmd, long state, id visible, id prefetched) {
  uint64_t detail = (uint64_t)state & 255;
  if (cellState && state == 1 && pthread_main_np()) {
    BOOL changed = ((long (*)(id, SEL))objc_msgSend)(obj, cellState) != state;
    BOOL vis = !sameSet(((id (*)(id, SEL))objc_msgSend)(obj, visibleSet), visible);
    BOOL pre = !sameSet(((id (*)(id, SEL))objc_msgSend)(obj, prefetchSet), prefetched);
    CGRect bounds = obj.bounds;
    UIWindow *window = obj.window;
    unsigned shape = !window ? 0 : bounds.size.height > window.bounds.size.height ? 1 : 2;
    detail |= (uint64_t)(8 | (changed << 2) | (vis << 1) | pre) << 8;
    detail |= (uint64_t)shape << 12;
  }
  uint64_t t = stamp();
  cells(obj, cmd, state, visible, prefetched);
  note(1, detail, t);
}
static void (*page)(id, SEL, unsigned long);
static void observePage(id obj, SEL cmd, unsigned long state) {
  uint64_t t = stamp();
  page(obj, cmd, state);
  note(2, state, t);
}
static void (*listLayout)(id, SEL);
static void observeList(id obj, SEL cmd) {
  uint64_t t = stamp();
  listLayout(obj, cmd);
  note(3, 0, t);
}
static void (*folderLayout)(id, SEL);
static void observeFolder(id obj, SEL cmd) {
  uint64_t t = stamp();
  folderLayout(obj, cmd);
  note(4, 0, t);
}
static void (*nativeSend)(id, SEL, id);
static void observeSend(id obj, SEL cmd, id event) {
  uint64_t t = stamp();
  nativeSend(obj, cmd, event);
  note(5, 0, t);
}

static IMP install(Class cls, const char *name, const char *type, IMP replacement) {
  SEL selector = sel_registerName(name);
  Method m = cls ? class_getInstanceMethod(cls, selector) : NULL;
  if (!m || strcmp(type, method_getTypeEncoding(m))) return NULL;
  IMP old = method_getImplementation(m);
  if (class_addMethod(cls, selector, replacement, type)) return old;
  return method_setImplementation(m, replacement);
}

__attribute__((constructor)) static void measureHome(void) {
  if (!getenv("IDROID_DUAL_PANEL") || strcmp(getprogname(), "SpringBoard")) return;
  dispatch_async(dispatch_get_main_queue(), ^{
    Class list = objc_lookUpClass("SBIconListView");
    SEL current = sel_registerName("cellVisibility");
    visibleSet = sel_registerName("visibleGridCellIndexes");
    prefetchSet = sel_registerName("prefetchedGridCellIndexes");
    Method mode = class_getInstanceMethod(list, current);
    Method visible = class_getInstanceMethod(list, visibleSet);
    Method prefetch = class_getInstanceMethod(list, prefetchSet);
    if (mode && visible && prefetch && !strcmp(method_getTypeEncoding(mode), "q16@0:8") &&
        !strcmp(method_getTypeEncoding(visible), "@16@0:8") &&
        !strcmp(method_getTypeEncoding(prefetch), "@16@0:8"))
      cellState = current;
    cells = (void *)install(list, "setCellVisibility:visibleGridCellIndexes:prefetchedGridCellIndexes:",
                            "v40@0:8q16@24@32", (IMP)observeCells);
    page = (void *)install(list, "setContentVisibility:", "v24@0:8Q16", (IMP)observePage);
    listLayout = (void *)install(list, "layoutSubviews", "v16@0:8", (IMP)observeList);
    folderLayout = (void *)install(objc_lookUpClass("SBRootFolderView"), "layoutSubviews",
                                   "v16@0:8", (IMP)observeFolder);
    Class app = object_getClass(UIApplication.sharedApplication);
    if (app != UIApplication.class)
      nativeSend = (void *)install(app, "sendEvent:", "v24@0:8@16", (IMP)observeSend);
  });
}
