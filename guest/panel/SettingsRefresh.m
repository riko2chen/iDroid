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

__attribute__((constructor)) static void settingsRefresh(void) {
  if (![NSBundle.mainBundle.bundleIdentifier isEqualToString:@"com.apple.Preferences"]) return;
  dispatch_async(dispatch_get_main_queue(), ^{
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
