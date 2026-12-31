// SPDX-License-Identifier: GPL-3.0-or-later
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>

// The Settings list on a dual 120 Hz panel requests 60 Hz even when UIKit
// is receiving 120 touch samples a second. Vote for the panel rate during
// interactive tracking only. The link never synthesizes a UI update.
@interface IDroidSettingsRefresh : NSObject
@end

@implementation IDroidSettingsRefresh {
  CADisplayLink *_link;
  NSUInteger _depth;
}

- (void)tick:(CADisplayLink *)sender {}

- (void)tracking:(BOOL)active {
  if (!active) {
    if (!_depth || --_depth) return;
    [_link invalidate];
    _link = nil;
    return;
  }
  if (_depth++) return;
  for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
    if (scene.activationState != UISceneActivationStateForegroundActive ||
        ![scene isKindOfClass:UIWindowScene.class]) continue;
    UIWindowScene *window = (UIWindowScene *)scene;
    if (window.screen.maximumFramesPerSecond < 120) continue;
    _link = [window displayLinkWithTarget:self selector:@selector(tick:)];
    _link.preferredFrameRateRange = CAFrameRateRangeMake(120, 120, 120);
    [_link addToRunLoop:NSRunLoop.mainRunLoop forMode:UITrackingRunLoopMode];
    break;
  }
}
@end

// Settings can pass through a landscape scene while unfolding. UIKit hides the
// status bar there. The final portrait size can arrive without another size
// class change, leaving the bar hidden above an already restored safe area.
static void restoreBookStatus(UIWindow *window, NSUInteger attempts) {
  if (!window.isKeyWindow || window.hidden || !attempts) return;
  CGSize size = window.bounds.size;
  UIWindowScene *scene = window.windowScene;
  if (size.height > size.width && size.width * 1.5 > size.height &&
      window.safeAreaInsets.top > 0 && scene.activationState == UISceneActivationStateForegroundActive &&
      scene.statusBarManager.statusBarHidden) {
    UIViewController *root = window.rootViewController;
    UIViewController *owner = root;
    for (NSUInteger depth = 0; depth < 10; ++depth) {
      if (!owner || owner.presentedViewController) return;
      UIViewController *child = owner.childViewControllerForStatusBarHidden;
      if (!child) {
        if (!owner.prefersStatusBarHidden) {
          [owner setNeedsStatusBarAppearanceUpdate];
          if (owner != root) [root setNeedsStatusBarAppearanceUpdate];
        }
        return;
      }
      owner = child;
    }
    return;
  }

  // Only follow a transition for a bounded time. An inactive window must
  // not be kept alive by the pending check.
  __weak UIWindow *weakWindow = window;
  dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10), dispatch_get_main_queue(), ^{
    restoreBookStatus(weakWindow, attempts - 1);
  });
}

static void observeBookStatus(void) {
  NSHashTable<UIWindow *> *seen = [NSHashTable weakObjectsHashTable];
  void (^observe)(UIWindow *) = ^(UIWindow *window) {
    if (![window isKindOfClass:UIWindow.class] || [seen containsObject:window]) return;
    [seen addObject:window];
    [window registerForTraitChanges:@[UITraitHorizontalSizeClass.class, UITraitVerticalSizeClass.class]
                        withHandler:^(id<UITraitEnvironment> environment, UITraitCollection *previous) {
      UIWindow *changed = (UIWindow *)environment;
      CGSize size = changed.bounds.size;
      if (size.width >= size.height || changed.safeAreaInsets.top <= 0) restoreBookStatus(changed, 20);
    }];
  };
  NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
  [center addObserverForName:UIWindowDidBecomeKeyNotification object:nil queue:NSOperationQueue.mainQueue
                  usingBlock:^(NSNotification *note) {
    observe(note.object);
  }];
  [center addObserverForName:UISceneDidActivateNotification object:nil queue:NSOperationQueue.mainQueue
                  usingBlock:^(NSNotification *note) {
    if ([note.object isKindOfClass:UIWindowScene.class]) observe(((UIWindowScene *)note.object).keyWindow);
  }];
}

__attribute__((constructor)) static void settingsRefresh(void) {
  if (![NSBundle.mainBundle.bundleIdentifier isEqualToString:@"com.apple.Preferences"]) return;
  dispatch_async(dispatch_get_main_queue(), ^{
    observeBookStatus();
    IDroidSettingsRefresh *refresh = [IDroidSettingsRefresh new];
    CFRunLoopObserverRef observer = CFRunLoopObserverCreateWithHandler(NULL,
        kCFRunLoopEntry | kCFRunLoopExit, true, 0, ^(CFRunLoopObserverRef token, CFRunLoopActivity action) {
      [refresh tracking:action == kCFRunLoopEntry];
    });
    if (observer) {
      CFRunLoopAddObserver(CFRunLoopGetMain(), observer, (__bridge CFStringRef)UITrackingRunLoopMode);
      CFRelease(observer);
    }
  });
}
