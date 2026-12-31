// SPDX-License-Identifier: GPL-3.0-or-later
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include <stdlib.h>
#include <string.h>

// The cover Home pager can select the 80 Hz ProMotion tier during a slow
// drag. Ask for the configured 120 Hz rate only while a finger moves the pager.
static const NSTimeInterval motionTimeout = 0.25;
static Class homeWindowClass;

static BOOL isCoverWindow(UIWindow *window) {
  if (!window || window.hidden) return NO;
  UIScreen *screen = window.screen;
  CGSize size = screen.bounds.size;
  // The enabled Duo layout is a tall portrait cover and a nearly square book.
  return screen.maximumFramesPerSecond >= 120 && size.width > 0 && size.height >= 2 * size.width;
}

@interface IDroidDuoHomeRefresh : NSObject
- (void)observeEvent:(UIEvent *)event;
@end

@implementation IDroidDuoHomeRefresh {
  __weak UITouch *_touch;
  __weak UIWindow *_window;
  __weak UIWindowScene *_scene;
  CGPoint _anchorPoint;
  CGPoint _lastPoint;
  NSTimeInterval _lastMotion;
  CADisplayLink *_link;
}

- (void)stopVote {
  [_link invalidate];
  _link = nil;
}

- (void)reset {
  [self stopVote];
  _touch = nil;
  _window = nil;
  _scene = nil;
}

- (void)tick:(CADisplayLink *)link {
  UIWindow *window = _window;
  if (!_touch || !isCoverWindow(window) || window.windowScene != _scene) {
    [self reset];
  } else if (link.timestamp - _lastMotion >= motionTimeout) {
    _anchorPoint = _lastPoint;
    [self stopVote];
  }
}

- (void)observeEvent:(UIEvent *)event {
  if (event.type != UIEventTypeTouches) return;
  NSSet<UITouch *> *touches = event.allTouches;
  if (touches.count != 1) {
    if (_touch) [self reset];
    return;
  }
  UITouch *touch = touches.anyObject;
  if (touch.phase == UITouchPhaseBegan) {
    [self reset];
    UIWindow *window = touch.window;
    if (![window isKindOfClass:homeWindowClass] || !isCoverWindow(window)) return;
    _touch = touch;
    _window = window;
    _scene = window.windowScene;
    _anchorPoint = _lastPoint = [touch locationInView:window];
    _lastMotion = touch.timestamp;
    return;
  }

  if (_touch != touch) return;
  if (touch.phase == UITouchPhaseEnded || touch.phase == UITouchPhaseCancelled) {
    [self reset];
    return;
  }
  if (touch.phase != UITouchPhaseMoved) return;
  UIWindow *window = _window;
  UIWindowScene *scene = window.windowScene;
  if (touch.window != window || scene != _scene || !isCoverWindow(window)) {
    [self reset];
    return;
  }

  NSTimeInterval timestamp = touch.timestamp;
  if (timestamp <= _lastMotion || CACurrentMediaTime() - timestamp >= motionTimeout) return;
  CGPoint point = [touch locationInView:window];
  if (CGPointEqualToPoint(point, _lastPoint)) return;
  _lastPoint = point;
  _lastMotion = timestamp;
  if (_link) return;

  CGFloat dx = fabs(point.x - _anchorPoint.x);
  CGFloat dy = fabs(point.y - _anchorPoint.y);
  if (dx < 6 || dx < 1.2 * dy) return;
  if (@available(iOS 27.0, *)) {
    _link = [scene displayLinkWithTarget:self selector:@selector(tick:)];
  }
  _link.preferredFrameRateRange = CAFrameRateRangeMake(120, 120, 120);
  [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
}

@end

static IDroidDuoHomeRefresh *homeRefresh;
static void (*originalSendEvent)(UIApplication *, SEL, UIEvent *);

static void sendEvent(UIApplication *app, SEL selector, UIEvent *event) {
  [homeRefresh observeEvent:event];
  originalSendEvent(app, selector, event);
}

__attribute__((constructor)) static void installDuoHomeRefresh(void) {
  // ikernel sets this only for SpringBoard with the alternate bundle metadata.
  const char *enabled = getenv("IDROID_DUO_HOME_REFRESH");
  if (!enabled || strcmp(enabled, "1")) return;
  dispatch_async(dispatch_get_main_queue(), ^{
    homeWindowClass = objc_lookUpClass("SBHomeScreenWindow");
    if (!homeWindowClass) return;
    Class application = object_getClass(UIApplication.sharedApplication);
    SEL selector = @selector(sendEvent:);
    Method method = class_getInstanceMethod(application, selector);
    if (!application || application == UIApplication.class || !method) return;
    const char *encoding = method_getTypeEncoding(method);
    if (!encoding || strcmp(encoding, "v24@0:8@16")) return;
    homeRefresh = [IDroidDuoHomeRefresh new];
    originalSendEvent = (void *)method_getImplementation(method);
    if (!class_addMethod(application, selector, (IMP)sendEvent, encoding)) {
      originalSendEvent = (void *)method_setImplementation(method, (IMP)sendEvent);
    }
  });
}
