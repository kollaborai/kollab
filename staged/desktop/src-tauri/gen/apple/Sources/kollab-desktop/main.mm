#import <UIKit/UIKit.h>
#include "bindings/bindings.h"

// App switcher cover (#2152). iOS shows the app switcher card as soon as the app resigns
// active, before the web page can repaint, so a native view hides the content until the
// app is active again. The web lock screen then decides whether Face ID is needed.
static UIView *kollabSwitcherCover;

static UIWindow *kollabKeyWindow(void) {
	for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
		if (![scene isKindOfClass:UIWindowScene.class]) continue;
		for (UIWindow *window in ((UIWindowScene *)scene).windows) {
			if (window.isKeyWindow) return window;
		}
	}
	return nil;
}

static void kollabWatchSwitcher(void) {
	NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
	NSOperationQueue *main = NSOperationQueue.mainQueue;
	[center addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:main
		usingBlock:^(NSNotification *note) {
			UIWindow *window = kollabKeyWindow();
			if (!window || kollabSwitcherCover) return;
			kollabSwitcherCover = [[UIView alloc] initWithFrame:window.bounds];
			kollabSwitcherCover.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
			kollabSwitcherCover.backgroundColor = [UIColor colorWithRed:0.04 green:0.04 blue:0.04 alpha:1];
			[window addSubview:kollabSwitcherCover];
		}];
	[center addObserverForName:UIApplicationDidBecomeActiveNotification object:nil queue:main
		usingBlock:^(NSNotification *note) {
			[kollabSwitcherCover removeFromSuperview];
			kollabSwitcherCover = nil;
		}];
}

int main(int argc, char * argv[]) {
	kollabWatchSwitcher();
	ffi::start_app();
	return 0;
}
