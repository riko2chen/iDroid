// SPDX-License-Identifier: GPL-3.0-or-later
#import <Foundation/Foundation.h>
#import <UIKit/UIApplication.h>
#import <UIKit/UITraitCollection.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <stdlib.h>
#include <string.h>

// SpringBoard 24B91034 reserves a compatibility strip for Settings on Duo.
// Use its fill policy both when it configures the app's display and when the
// scene host lays it out. Changing the host alone scales a narrower app view.
static __thread BOOL settingsConfiguration;
static char filledStrip;

typedef struct { double width, height; } DisplaySize;
typedef struct { double x, y; DisplaySize size; } DisplayRect;

static BOOL (*originalShouldFill)(id, SEL);
static BOOL (*originalIsFilling)(id, SEL);
static void (*originalSetFilling)(id, SEL, BOOL);
static id (*originalDisplayConfiguration)(id, SEL, id, DisplaySize, NSUInteger, BOOL, BOOL);
static id (*originalJailedConfiguration)(id, SEL);
static id (*originalResizingConfiguration)(id, SEL, DisplayRect, id);
static id (*originalLaunchContext)(id, SEL, id);
static id (*originalCreateSettings)(id, SEL, id, id);
static void (*originalModifySettings)(id, SEL, id, id, id);
static UIStatusBarStyle (*originalCurrentStatusBarStyle)(id, SEL);
static UIStatusBarStyle (*originalDefaultStatusBarStyle)(id, SEL);
static id (*originalStatusBarRequest)(id, SEL, UIStatusBarStyle);
static UIStatusBarStyle (*originalProviderStatusBarStyle)(id, SEL);
static UIStatusBarStyle (*originalProviderStatusBarPartStyle)(id, SEL, id);

static Method typed(Class owner, const char *name, const char *encoding) {
  if (!owner) return NULL;
  Method method = class_getInstanceMethod(owner, sel_registerName(name));
  return method && !strcmp(method_getTypeEncoding(method), encoding) ? method : NULL;
}

static id objectProperty(id object, const char *name) {
  if (!object || !typed(object_getClass(object), name, "@16@0:8")) return nil;
  return ((id (*)(id, SEL))objc_msgSend)(object, sel_registerName(name));
}

static BOOL isSettings(id owner) {
  id bundle = objectProperty(owner, "bundleIdentifier");
  if (!bundle) bundle = objectProperty(owner, "applicationBundleIdentifier");
  if (!bundle) bundle = objectProperty(objectProperty(owner, "application"), "bundleIdentifier");
  return [bundle isKindOfClass:NSString.class] && [bundle isEqualToString:@"com.apple.Preferences"];
}

static BOOL shouldFill(id self, SEL cmd) {
  return isSettings(self) || originalShouldFill(self, cmd);
}

static BOOL isFilling(id self, SEL cmd) {
  return originalIsFilling(self, cmd) || objc_getAssociatedObject(self, &filledStrip) != nil;
}

static void setFilling(id self, SEL cmd, BOOL fill) {
  if (!isSettings(self)) {
    originalSetFilling(self, cmd, fill);
    return;
  }
  // Let the setter observe native state during the transition.
  objc_setAssociatedObject(self, &filledStrip, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
  originalSetFilling(self, cmd, YES);
  if (!originalIsFilling(self, sel_registerName("isFillingCompatibilityReservedStrip"))) {
    objc_setAssociatedObject(self, &filledStrip, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
  }
}

static UIUserInterfaceStyle userInterfaceStyle(id traits) {
  const char *name = "userInterfaceStyle";
  if (!traits || !typed(object_getClass(traits), name, "q16@0:8")) return UIUserInterfaceStyleUnspecified;
  return ((UIUserInterfaceStyle (*)(id, SEL))objc_msgSend)(traits, sel_registerName(name));
}

static UIStatusBarStyle contrastingStatusBarStyle(id windowScene, UIStatusBarStyle style) {
  id traits = objectProperty(windowScene, "traitCollection");
  UIUserInterfaceStyle appearance = userInterfaceStyle(traits);
  if (appearance == UIUserInterfaceStyleUnspecified) {
    Class traitCollection = objc_lookUpClass("UITraitCollection");
    appearance = userInterfaceStyle(objectProperty(traitCollection, "currentTraitCollection"));
  }
  if (appearance == UIUserInterfaceStyleLight) return UIStatusBarStyleDarkContent;
  if (appearance == UIUserInterfaceStyleDark) return UIStatusBarStyleLightContent;
  return style;
}

static UIStatusBarStyle settingsStatusBarStyle(id scene, UIStatusBarStyle style) {
  // With the strip filled, the status bar uses the Settings surface as its
  // background. A fold can request this style before the new host is ready.
  if (!isSettings(scene)) return style;
  return contrastingStatusBarStyle(objectProperty(scene, "_windowScene"), style);
}

static UIStatusBarStyle settingsProviderStatusBarStyle(id provider, UIStatusBarStyle style) {
  // The cover's status bar can query the provider directly while presenting
  // Settings, bypassing the style request produced by its scene handle.
  id identifier = objectProperty(provider, "statusBarSceneIdentifier");
  if (![identifier isKindOfClass:NSString.class]) return style;
  if ([identifier isEqualToString:@"com.apple.Preferences"] ||
      [identifier hasPrefix:@"com.apple.Preferences-"] ||
      [identifier hasPrefix:@"sceneID:com.apple.Preferences-"]) {
    return contrastingStatusBarStyle(objectProperty(provider, "windowScene"), style);
  }
  return style;
}

static UIStatusBarStyle currentStatusBarStyle(id self, SEL cmd) {
  return settingsStatusBarStyle(self, originalCurrentStatusBarStyle(self, cmd));
}

static UIStatusBarStyle defaultStatusBarStyle(id self, SEL cmd) {
  return settingsStatusBarStyle(self, originalDefaultStatusBarStyle(self, cmd));
}

static id statusBarRequest(id self, SEL cmd, UIStatusBarStyle style) {
  return originalStatusBarRequest(self, cmd, settingsStatusBarStyle(self, style));
}

static UIStatusBarStyle providerStatusBarStyle(id self, SEL cmd) {
  return settingsProviderStatusBarStyle(self, originalProviderStatusBarStyle(self, cmd));
}

static UIStatusBarStyle providerStatusBarPartStyle(id self, SEL cmd, id identifier) {
  return settingsProviderStatusBarStyle(self, originalProviderStatusBarPartStyle(self, cmd, identifier));
}

static id displayConfiguration(id self, SEL cmd, id base, DisplaySize size, NSUInteger hinge,
                              BOOL orientationLocked, BOOL fill) {
  return originalDisplayConfiguration(self, cmd, base, size, hinge, orientationLocked,
                                      fill || settingsConfiguration);
}

static id jailedConfiguration(id self, SEL cmd) {
  BOOL previous = settingsConfiguration;
  settingsConfiguration = isSettings(self);
  id configuration = originalJailedConfiguration(self, cmd);
  settingsConfiguration = previous;
  return configuration;
}

static id resizingConfiguration(id self, SEL cmd, DisplayRect frame, id base) {
  BOOL previous = settingsConfiguration;
  settingsConfiguration = isSettings(self);
  id configuration = originalResizingConfiguration(self, cmd, frame, base);
  settingsConfiguration = previous;
  return configuration;
}

static id launchContext(id self, SEL cmd, id configuration) {
  BOOL previous = settingsConfiguration;
  settingsConfiguration = isSettings(self);
  id context = originalLaunchContext(self, cmd, configuration);
  settingsConfiguration = previous;
  return context;
}

static id createSettings(id self, SEL cmd, id context, id entity) {
  BOOL previous = settingsConfiguration;
  settingsConfiguration = isSettings(self);
  id settings = originalCreateSettings(self, cmd, context, entity);
  settingsConfiguration = previous;
  return settings;
}

static void modifySettings(id self, SEL cmd, id scene, id context, id entity) {
  BOOL previous = settingsConfiguration;
  settingsConfiguration = isSettings(self);
  originalModifySettings(self, cmd, scene, context, entity);
  settingsConfiguration = previous;
}

__attribute__((constructor)) static void installDuoLayout(void) {
  if (!getenv("IDROID_DUAL_PANEL")) return;
  Class application = objc_lookUpClass("SBApplication");
  Class scene = objc_lookUpClass("SBApplicationSceneHandle");
  Class deviceScene = objc_lookUpClass("SBDeviceApplicationSceneHandle");
  Method should = typed(deviceScene, "shouldFillCompatibilityReservedStrip", "B16@0:8");
  Method filling = typed(deviceScene, "isFillingCompatibilityReservedStrip", "B16@0:8");
  Method set = typed(deviceScene, "_setFillingCompatibilityReservedStrip:", "v20@0:8B16");
  Method configure = typed(object_getClass(application),
      "restrictedDisplayConfigurationForLimitedResizingApp:size:hingeEdge:isOrientationLocked:fillsReservedStrip:",
      "@56@0:8@16{CGSize=dd}24Q40B48B52");
  Method jailed = typed(deviceScene, "_potentiallyJailedDisplayConfiguration", "@16@0:8");
  Method resize = typed(deviceScene, "_fakedResizingDisplayConfigurationForFrame:baseDisplayConfiguration:",
      "@56@0:8{CGRect={CGPoint=dd}{CGSize=dd}}16@48");
  Method launch = typed(application, "_prepareInitializationContextIfNecessaryForLaunchOnDisplayConfiguration:", "@24@0:8@16");
  Method create = typed(scene, "_createApplicationSceneSettingsFromContext:entity:", "@32@0:8@16@24");
  Method modify = typed(deviceScene, "_modifyApplicationSceneAndSceneSettings:fromRequestContext:entity:", "v40@0:8@16@24@32");
  if (!should || !filling || !set || !configure || !jailed || !resize || !launch || !create || !modify) return;

  originalDisplayConfiguration = (void *)method_setImplementation(configure, (IMP)displayConfiguration);
  originalJailedConfiguration = (void *)method_setImplementation(jailed, (IMP)jailedConfiguration);
  originalResizingConfiguration = (void *)method_setImplementation(resize, (IMP)resizingConfiguration);
  originalLaunchContext = (void *)method_setImplementation(launch, (IMP)launchContext);
  originalCreateSettings = (void *)method_setImplementation(create, (IMP)createSettings);
  originalModifySettings = (void *)method_setImplementation(modify, (IMP)modifySettings);
  originalIsFilling = (void *)method_setImplementation(filling, (IMP)isFilling);
  originalShouldFill = (void *)method_setImplementation(should, (IMP)shouldFill);
  originalSetFilling = (void *)method_setImplementation(set, (IMP)setFilling);
  Method currentStyle = typed(deviceScene, "currentStatusBarStyle", "q16@0:8");
  if (currentStyle) {
    originalCurrentStatusBarStyle = (void *)method_setImplementation(currentStyle, (IMP)currentStatusBarStyle);
  }
  Method defaultStyle = typed(deviceScene, "defaultStatusBarStyle", "q16@0:8");
  if (defaultStyle) {
    originalDefaultStatusBarStyle = (void *)method_setImplementation(defaultStyle, (IMP)defaultStatusBarStyle);
  }
  Method request = typed(deviceScene, "statusBarEffectiveStyleRequestWithStyle:", "@24@0:8q16");
  if (request) originalStatusBarRequest = (void *)method_setImplementation(request, (IMP)statusBarRequest);

  Class provider = objc_lookUpClass("SBDeviceApplicationSceneStatusBarStateProvider_Base");
  Method providerStyle = typed(provider, "statusBarStyle", "q16@0:8");
  Method providerPartStyle = typed(provider, "statusBarStyleForPartWithIdentifier:", "q24@0:8@16");
  if (providerStyle && providerPartStyle && typed(provider, "statusBarSceneIdentifier", "@16@0:8")) {
    originalProviderStatusBarStyle = (void *)method_setImplementation(providerStyle, (IMP)providerStatusBarStyle);
    originalProviderStatusBarPartStyle = (void *)method_setImplementation(providerPartStyle, (IMP)providerStatusBarPartStyle);
  }
}
