// SPDX-License-Identifier: GPL-3.0-or-later
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include <stdio.h>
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

// A tap or Home gesture only arms observation. Native paging and finite
// geometry animations are the signals that keep the display link alive.
static const NSTimeInterval transitionArmTime = 0.30;
static const NSTimeInterval transitionMaxTime = 2.0;
static Class iconScrollClass;
static Class systemGestureWindowClass;
static BOOL traceDemand;

static BOOL activeOnScreen(UIWindow *window, UIScreen *screen) {
  UIWindowScene *scene = window.windowScene;
  return window && !window.hidden && scene && scene.screen == screen &&
      scene.activationState != UISceneActivationStateBackground &&
      scene.activationState != UISceneActivationStateUnattached;
}

static BOOL movesGeometry(CAAnimation *animation) {
  if ([animation isKindOfClass:CAAnimationGroup.class]) {
    for (CAAnimation *child in ((CAAnimationGroup *)animation).animations)
      if (movesGeometry(child)) return YES;
  }
  if (![animation isKindOfClass:CAPropertyAnimation.class]) return NO;
  NSString *path = ((CAPropertyAnimation *)animation).keyPath;
  NSString *property = [path componentsSeparatedByString:@"."].firstObject;
  return [property isEqualToString:@"position"] || [property isEqualToString:@"bounds"] ||
      [property isEqualToString:@"transform"];
}

static UIWindow *layerWindow(CALayer *layer) {
  for (CALayer *ancestor = layer; ancestor; ancestor = ancestor.superlayer) {
    id owner = ancestor.delegate;
    if ([owner isKindOfClass:UIView.class]) {
      UIView *view = owner;
      return [view isKindOfClass:UIWindow.class] ? (UIWindow *)view : view.window;
    }
  }
  return nil;
}

@interface IDroidCADemand : NSObject
- (void)observeEvent:(UIEvent *)event;
- (void)updateVote;
- (void)addedAnimation:(CAAnimation *)animation toLayer:(CALayer *)layer key:(NSString *)key;
@end

@implementation IDroidCADemand {
  __weak UITouch *_touch;
  __weak UIWindow *_window;
  __weak UIScreen *_screen;
  __weak UIWindowScene *_scene;
  __weak UIScrollView *_pager;
  CGPoint _anchorPoint;
  CGPoint _lastPoint;
  NSTimeInterval _lastMotion;
  NSTimeInterval _armedUntil;
  BOOL _pageDrag;
  BOOL _moved;
  BOOL _homeGesture;
  unsigned _observedRates[4];
  const char *_reason;
  CADisplayLink *_link;
  NSMapTable<CALayer *, NSMutableDictionary<NSString *, NSNumber *> *> *_animations;
}

- (void)stopVote {
  if (_link && traceDemand) {
    fprintf(stderr, "idroid ca demand stop time=%.3f periods_60_80_120_other=%u:%u:%u:%u\n",
            CACurrentMediaTime(), _observedRates[0], _observedRates[1],
            _observedRates[2], _observedRates[3]);
    memset(_observedRates, 0, sizeof(_observedRates));
    _reason = NULL;
  }
  [_link invalidate];
  _link = nil;
}

- (void)reset {
  [self stopVote];
  _touch = nil;
  _window = nil;
  _screen = nil;
  _scene = nil;
  _pager = nil;
  _armedUntil = 0;
  _pageDrag = _moved = _homeGesture = NO;
  [_animations removeAllObjects];
}

- (BOOL)hasAnimationsAt:(NSTimeInterval)now {
  BOOL active = NO;
  for (CALayer *layer in _animations.keyEnumerator.allObjects) {
    NSMutableDictionary<NSString *, NSNumber *> *keys = [_animations objectForKey:layer];
    if (!activeOnScreen(layerWindow(layer), _screen)) {
      [_animations removeObjectForKey:layer];
      continue;
    }
    for (NSString *key in keys.allKeys) {
      if (now < keys[key].doubleValue && [layer animationForKey:key]) active = YES;
      else [keys removeObjectForKey:key];
    }
    if (!keys.count) [_animations removeObjectForKey:layer];
  }
  return active;
}

- (void)tick:(CADisplayLink *)link {
  if (traceDemand) {
    NSTimeInterval period = link.targetTimestamp - link.timestamp;
    unsigned rate = 3;
    if (fabs(period - 1.0 / 60) < 0.001) rate = 0;
    else if (fabs(period - 1.0 / 80) < 0.001) rate = 1;
    else if (fabs(period - 1.0 / 120) < 0.001) rate = 2;
    ++_observedRates[rate];
  }
  [self updateVote];
}

- (void)updateVote {
  UIWindowScene *scene = _scene;
  UIScreen *screen = _screen;
  if (!scene || !screen || scene.screen != screen || screen.maximumFramesPerSecond < 120 ||
      scene.activationState == UISceneActivationStateBackground ||
      scene.activationState == UISceneActivationStateUnattached) {
    [self reset];
    return;
  }
  NSTimeInterval now = CACurrentMediaTime();
  if (_pageDrag && (!_touch || now - _lastMotion >= motionTimeout)) {
    _pageDrag = NO;
    _anchorPoint = _lastPoint;
  }
  UIScrollView *pager = _pager;
  BOOL pagerActive = activeOnScreen(pager.window, screen);
  BOOL dragging = pagerActive && _pageDrag && pager.isDragging;
  BOOL decelerating = pagerActive && pager.isDecelerating;
  BOOL animating = [self hasAnimationsAt:now];
  if (!dragging && !decelerating && !animating) {
    [self stopVote];
    return;
  }
  if (!_link) {
    if (@available(iOS 27.0, *)) {
      _link = [scene displayLinkWithTarget:self selector:@selector(tick:)];
    }
    _link.preferredFrameRateRange = CAFrameRateRangeMake(120, 120, 120);
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
  }
  if (_link && traceDemand) {
    const char *reason = dragging ? "drag" : decelerating ? "deceleration" : "animation";
    if (!_reason || strcmp(_reason, reason)) {
      fprintf(stderr, "idroid ca demand time=%.3f reason=%s\n", now, reason);
      _reason = reason;
    }
  }
}

- (void)observeEvent:(UIEvent *)event {
  if (event.type != UIEventTypeTouches) return;
  if (event.allTouches.count != 1) {
    [self reset];
    return;
  }
  UITouch *touch = event.allTouches.anyObject;
  UIWindow *window = touch.window;
  NSTimeInterval now = CACurrentMediaTime();
  if (touch.phase == UITouchPhaseBegan) {
    UIScreen *screen = window.windowScene.screen;
    BOOL homeWindow = [window isKindOfClass:homeWindowClass];
    CGPoint point = [touch locationInView:window];
    CGRect bounds = window.bounds;
    BOOL homeGesture = [window isKindOfClass:systemGestureWindowClass] &&
        bounds.origin.y + bounds.size.height - point.y <= 44;
    if (screen != _screen || _touch) [self reset];
    if ((!homeWindow && !homeGesture) || screen.maximumFramesPerSecond < 120 ||
        !activeOnScreen(window, screen)) return;
    _touch = touch;
    _window = window;
    _scene = window.windowScene;
    _screen = screen;
    _anchorPoint = _lastPoint = point;
    _lastMotion = touch.timestamp;
    _homeGesture = homeGesture;
    _pageDrag = _moved = NO;
    _armedUntil = homeGesture ? now + transitionArmTime : 0;
    _pager = nil;
    for (UIView *view = touch.view; view; view = view.superview) {
      if ([view isKindOfClass:iconScrollClass]) {
        _pager = (UIScrollView *)view;
        break;
      }
    }
    return;
  }
  if (_touch != touch) return;
  if (!window && (touch.phase == UITouchPhaseEnded || touch.phase == UITouchPhaseCancelled))
    window = _window;
  if (window != _window || window.windowScene != _scene || !activeOnScreen(window, _screen)) {
    [self reset];
    return;
  }
  if (touch.phase == UITouchPhaseEnded || touch.phase == UITouchPhaseCancelled) {
    BOOL finished = touch.phase == UITouchPhaseEnded || _homeGesture;
    _armedUntil = finished && (!_moved || _homeGesture) ? now + transitionArmTime : 0;
    _touch = nil;
    _pageDrag = NO;
    return;
  }
  if (touch.phase != UITouchPhaseMoved || touch.timestamp <= _lastMotion ||
      now - touch.timestamp >= motionTimeout) return;
  CGPoint point = [touch locationInView:window];
  if (CGPointEqualToPoint(point, _lastPoint)) return;
  _lastPoint = point;
  _lastMotion = touch.timestamp;
  CGFloat dx = fabs(point.x - _anchorPoint.x);
  CGFloat dy = fabs(point.y - _anchorPoint.y);
  _moved |= dx >= 6 || dy >= 6;
  _pageDrag |= dx >= 6 && dx >= 1.2 * dy;
  if (_homeGesture) _armedUntil = now + transitionArmTime;
}

- (void)addedAnimation:(CAAnimation *)animation toLayer:(CALayer *)layer key:(NSString *)key {
  NSTimeInterval now = CACurrentMediaTime();
  if (now >= _armedUntil || !key || !animation.removedOnCompletion ||
      animation.repeatCount || animation.repeatDuration || !movesGeometry(animation) ||
      !activeOnScreen(layerWindow(layer), _screen)) return;
  if (!_animations) _animations = [NSMapTable weakToStrongObjectsMapTable];
  NSMutableDictionary<NSString *, NSNumber *> *keys = [_animations objectForKey:layer];
  if (!keys) {
    keys = [NSMutableDictionary new];
    [_animations setObject:keys forKey:layer];
  }
  keys[key] = @(now + transitionMaxTime);
  [self updateVote];
}

@end

static IDroidDuoHomeRefresh *homeRefresh;
static IDroidCADemand *demand;
static void (*originalAddAnimation)(CALayer *, SEL, CAAnimation *, NSString *);

static void addAnimation(CALayer *layer, SEL selector, CAAnimation *animation, NSString *key) {
  originalAddAnimation(layer, selector, animation, key);
  if (NSThread.isMainThread) [demand addedAnimation:animation toLayer:layer key:key];
}
static void (*originalSendEvent)(UIApplication *, SEL, UIEvent *);

static void sendEvent(UIApplication *app, SEL selector, UIEvent *event) {
  [homeRefresh observeEvent:event];
  [demand observeEvent:event];
  originalSendEvent(app, selector, event);
  if (event.type == UIEventTypeTouches) [demand updateVote];
}

__attribute__((constructor)) static void installDuoHomeRefresh(void) {
  // ikernel sets this only for SpringBoard with the alternate bundle metadata.
  const char *enabled = getenv("IDROID_DUO_HOME_REFRESH");
  const char *policy = getenv("IDROID_CA_DEMAND_POLICY");
  BOOL useDemand = policy && !strcmp(policy, "1") && getenv("IDROID_DUAL_PANEL");
  if (!useDemand && (!enabled || strcmp(enabled, "1"))) return;
  if (useDemand && ![[NSBundle mainBundle].bundleIdentifier isEqualToString:@"com.apple.springboard"]) return;
  dispatch_async(dispatch_get_main_queue(), ^{
    homeWindowClass = objc_lookUpClass("SBHomeScreenWindow");
    if (!homeWindowClass) return;
    Class application = object_getClass(UIApplication.sharedApplication);
    SEL selector = @selector(sendEvent:);
    Method method = class_getInstanceMethod(application, selector);
    if (!application || application == UIApplication.class || !method) return;
    const char *encoding = method_getTypeEncoding(method);
    if (!encoding || strcmp(encoding, "v24@0:8@16")) return;
    if (useDemand) {
      iconScrollClass = objc_lookUpClass("SBIconScrollView");
      systemGestureWindowClass = objc_lookUpClass("_UISystemGestureWindow");
      Method add = class_getInstanceMethod(CALayer.class, @selector(addAnimation:forKey:));
      if (!iconScrollClass || !add || strcmp(method_getTypeEncoding(add), "v32@0:8@16@24")) return;
      const char *trace = getenv("IDROID_CA_DEMAND_TRACE");
      traceDemand = trace && !strcmp(trace, "1");
      demand = [IDroidCADemand new];
      originalAddAnimation = (void *)method_setImplementation(add, (IMP)addAnimation);
    } else {
      homeRefresh = [IDroidDuoHomeRefresh new];
    }
    originalSendEvent = (void *)method_getImplementation(method);
    if (!class_addMethod(application, selector, (IMP)sendEvent, encoding)) {
      originalSendEvent = (void *)method_setImplementation(method, (IMP)sendEvent);
    }
  });
}
