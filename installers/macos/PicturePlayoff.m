// PicturePlayoff.app's program: the game's window on a Mac.
//
// It runs the game server inside the app (Contents/Resources/python) as its child, shows how players join, and stops
// the game when it quits. pictureplayoff/desktop.py is the other side: the server prints a line of JSON whenever
// something happens, and stops when its stdin closes. So it never outlives the app, even one that was forced to quit.
//
// build.py compiles this for Apple silicon and Intel. The texts in T() are translated in the game's own language files
// (pictureplayoff/static/locales): build.py makes the app's Localizable.strings from them. As in the browser app, a
// word that means something else elsewhere has its context in front ("menu|Edit").

#import <Cocoa/Cocoa.h>
#import <CoreImage/CoreImage.h>

#define T(text) NSLocalizedString(text, nil)

typedef NS_ENUM(NSInteger, GameState) { GameStarting, GameRunning, GameStopping, GameFailed };

static const NSTimeInterval kQuitSeconds = 10;  // stopping takes about a second: after this long, the server is killed
static const CGFloat kWidth = 380;
static const NSUInteger kErrorBytes = 4000;     // what Python prints before the server has its log, if it can't start

static NSColor *Color(int rgb) {
    return [NSColor colorWithSRGBRed:((rgb >> 16) & 255) / 255.0 green:((rgb >> 8) & 255) / 255.0
                                blue:(rgb & 255) / 255.0 alpha:1];
}

// A button in the game's own colors, the same on every version of macOS.
@interface ColorButton : NSButton
@property NSColor *fill, *pressed;
@end

@implementation ColorButton
- (NSBezierPath *)shape {
    return [NSBezierPath bezierPathWithRoundedRect:self.bounds xRadius:10 yRadius:10];
}
- (void)drawRect:(NSRect)dirty {
    [(self.isHighlighted ? self.pressed : self.fill) setFill];
    [[self shape] fill];
    [super drawRect:dirty];
}
- (void)drawFocusRingMask {
    [[self shape] fill];
}
@end

@interface Game : NSObject <NSApplicationDelegate, NSWindowDelegate>
@property NSTask *server;
@property NSPipe *lifeline;  // the server's stdin: it stops when this closes
@property NSMutableData *errors;
@property GameState state;
@property BOOL saidStopped;
@property NSURL *url;  // the game on this computer
@property NSString *logPath;
@property id<NSObject> awake;
@property NSWindow *window;
@property NSStackView *stack;
@property NSTextField *status, *address, *hint, *note;
@property NSView *codeBox;
@property NSImageView *code;
@property ColorButton *mainButton, *stopButton;
@end

@implementation Game

// ---------------------------------------------------------------- the server
- (void)startServer {
    NSMutableArray *arguments = [@[@"-I", @"-B", @"-m", @"pictureplayoff", @"--app"] mutableCopy];
    // -I: only the Python inside the app, whatever else is installed. -B: never write into the app.
    // The app's own options go to the server: open -a PicturePlayoff --args --port 9000
    for (NSString *argument in [self options]) {
        [arguments addObject:argument];
    }
    NSTask *server = [NSTask new];
    server.executableURL = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"python/bin/python3"];
    server.arguments = arguments;
    server.currentDirectoryURL = [NSURL fileURLWithPath:NSHomeDirectory()];
    self.lifeline = [NSPipe pipe];
    NSPipe *news = [NSPipe pipe], *errors = [NSPipe pipe];
    server.standardInput = self.lifeline;
    server.standardOutput = news;
    server.standardError = errors;
    self.errors = [NSMutableData data];

    // The server has ended once its process is gone and everything it said has been read.
    dispatch_group_t ended = dispatch_group_create();
    dispatch_group_enter(ended);
    dispatch_group_enter(ended);
    __weak Game *weakSelf = self;
    server.terminationHandler = ^(NSTask *task) {
        (void)task;
        dispatch_group_leave(ended);
    };
    NSMutableData *unread = [NSMutableData data];
    news.fileHandleForReading.readabilityHandler = ^(NSFileHandle *handle) {
        NSData *more = handle.availableData;
        if (more.length == 0) {
            handle.readabilityHandler = nil;
            dispatch_group_leave(ended);
            return;
        }
        [unread appendData:more];
        NSData *newline = [NSData dataWithBytes:"\n" length:1];
        NSRange end;
        while ((end = [unread rangeOfData:newline options:0 range:NSMakeRange(0, unread.length)]).location != NSNotFound) {
            NSData *line = [unread subdataWithRange:NSMakeRange(0, end.location)];
            [unread replaceBytesInRange:NSMakeRange(0, NSMaxRange(end)) withBytes:NULL length:0];
            id facts = [NSJSONSerialization JSONObjectWithData:line options:0 error:NULL];
            if ([facts isKindOfClass:NSDictionary.class]) {
                [weakSelf onMain:@selector(hear:) with:facts];
            }
        }
    };
    errors.fileHandleForReading.readabilityHandler = ^(NSFileHandle *handle) {
        NSData *more = handle.availableData;
        if (more.length == 0) {
            handle.readabilityHandler = nil;
            return;
        }
        [weakSelf onMain:@selector(keepErrors:) with:more];
    };
    dispatch_group_notify(ended, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        [weakSelf onMain:@selector(serverEnded) with:nil];
    });

    NSError *problem = nil;
    if ([server launchAndReturnError:&problem]) {
        self.server = server;
    } else {
        [self failWith:problem.localizedDescription];
    }
}

// Run it on the main thread, in order, also while the app waits to quit. (Blocks sent to the main queue would wait too,
// if that's where the quit came from, and the app would never go.)
- (void)onMain:(SEL)selector with:(id)object {
    [self performSelectorOnMainThread:selector withObject:object waitUntilDone:NO modes:@[NSRunLoopCommonModes]];
}

- (void)keepErrors:(NSData *)more {
    [self.errors appendData:more];
    if (self.errors.length > kErrorBytes) {
        [self.errors replaceBytesInRange:NSMakeRange(0, self.errors.length - kErrorBytes) withBytes:NULL length:0];
    }
}

- (NSArray<NSString *> *)options {
    NSArray<NSString *> *all = NSProcessInfo.processInfo.arguments;
    NSMutableArray *ours = [NSMutableArray array];
    for (NSString *argument in [all subarrayWithRange:NSMakeRange(1, all.count - 1)]) {
        if (![argument hasPrefix:@"-psn_"]) {  // what older versions of macOS add
            [ours addObject:argument];
        }
    }
    return ours;
}

- (void)hear:(NSDictionary *)facts {
    NSString *event = facts[@"event"];
    if ([facts[@"url"] length]) {
        self.url = [NSURL URLWithString:facts[@"url"]];
    }
    if ([facts[@"log"] length]) {
        self.logPath = facts[@"log"];
    }
    if ([event isEqual:@"ready"]) {
        [self showAddress:[facts[@"join"] firstObject]];
        if (self.state == GameStarting) {
            [self become:GameRunning];
            [self openGameByItself];
        }
    } else if ([event isEqual:@"running"]) {
        // The game runs already, from the source code or an older version's Terminal window: show that one.
        [self openGameByItself];
        self.saidStopped = YES;
    } else if ([event isEqual:@"failed"]) {
        [self failWith:facts[@"problem"]];
    } else if ([event isEqual:@"stopped"]) {
        self.saidStopped = YES;
    }
}

- (void)serverEnded {
    if (self.state == GameStopping) {
        [NSApp replyToApplicationShouldTerminate:YES];
    } else if (self.saidStopped) {  // from Settings, say, or by an installer
        [NSApp terminate:nil];
    } else if (self.state != GameFailed) {
        NSString *printed = [[NSString alloc] initWithData:self.errors encoding:NSUTF8StringEncoding];
        NSArray *lines = [[printed ?: @"" stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet]
            componentsSeparatedByString:@"\n"];
        [self failWith:lines.lastObject];
    }
}

- (void)failWith:(NSString *)problem {
    self.hint.stringValue = problem.length ? problem : T(@"Its log says why.");
    [self become:GameFailed];
    [self showWindow];
}

// How many games are being played right now. The server is asked just before it's stopped; no answer counts as none.
- (NSInteger)gamesInPlay {
    if (self.state != GameRunning || self.url == nil) {
        return 0;
    }
    NSURLSessionConfiguration *configuration = NSURLSessionConfiguration.ephemeralSessionConfiguration;
    configuration.timeoutIntervalForRequest = 1;
    configuration.connectionProxyDictionary = @{};  // never ask a proxy about this computer
    NSURLSession *session = [NSURLSession sessionWithConfiguration:configuration];
    dispatch_semaphore_t answered = dispatch_semaphore_create(0);
    __block NSInteger games = 0;
    [[session dataTaskWithURL:[self.url URLByAppendingPathComponent:@"api/health"]
            completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        (void)response;
        id facts = data && !error ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        if ([facts isKindOfClass:NSDictionary.class]) {
            games = [facts[@"gamesInPlay"] integerValue];
        }
        dispatch_semaphore_signal(answered);
    }] resume];
    dispatch_semaphore_wait(answered, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(1.5 * NSEC_PER_SEC)));
    [session finishTasksAndInvalidate];
    return games;
}

// --------------------------------------------------------- starting, quitting
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    [self buildMenu];
    [self buildWindow];
    [self become:GameStarting];
    [self.window center];
    [self showWindow];
    // The game keeps its pace while the window is hidden behind others (App Nap would slow the app down).
    self.awake = [NSProcessInfo.processInfo beginActivityWithOptions:NSActivityUserInitiatedAllowingIdleSystemSleep
                                                              reason:@"Running the game"];
    [self startServer];
}

- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    (void)sender;
    if (!self.server.isRunning) {
        return NSTerminateNow;
    }
    if (self.state == GameStopping) {
        return NSTerminateLater;
    }
    if (![self sessionIsEnding] && [self gamesInPlay] > 0 && ![self isSure]) {
        return NSTerminateCancel;
    }
    [self become:GameStopping];
    NSTask *server = self.server;
    [server terminate];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(kQuitSeconds * NSEC_PER_SEC)),
                   dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        if (server.isRunning) {
            kill(server.processIdentifier, SIGKILL);
        }
    });
    return NSTerminateLater;  // serverEnded says when
}

// Whether macOS asks the app to quit because the person logs out, restarts or shuts down: no questions then.
- (BOOL)sessionIsEnding {
    NSAppleEventDescriptor *event = NSAppleEventManager.sharedAppleEventManager.currentAppleEvent;
    OSType reason = [event attributeDescriptorForKeyword:kAEQuitReason].enumCodeValue;
    return reason == kAEQuitAll || reason == kAEShutDown || reason == kAERestart || reason == kAEReallyLogOut;
}

- (BOOL)isSure {
    NSAlert *alert = [NSAlert new];
    alert.messageText = T(@"Stop PicturePlayoff?");
    alert.informativeText = T(@"A game is being played, and stopping ends it for everyone. Its finished rounds stay in the Gallery.");
    NSButton *stop = [alert addButtonWithTitle:T(@"Stop PicturePlayoff")];
    stop.hasDestructiveAction = YES;
    stop.keyEquivalent = @"";
    [alert addButtonWithTitle:T(@"Cancel")].keyEquivalent = @"\033";
    [self showWindow];
    return [alert runModal] == NSAlertFirstButtonReturn;
}

// Closing the window quits: the window is there as long as the game runs.
- (BOOL)windowShouldClose:(NSWindow *)window {
    (void)window;
    [NSApp terminate:nil];
    return NO;
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)visible {
    (void)sender;
    (void)visible;
    [self showWindow];
    return NO;
}

- (BOOL)applicationSupportsSecureRestorableState:(NSApplication *)app {
    (void)app;
    return YES;
}

- (void)showWindow {
    [self.window deminiaturize:nil];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
}

// ------------------------------------------------------------- what you can do
- (void)openGame:(id)sender {
    (void)sender;
    if (self.url) {
        [NSWorkspace.sharedWorkspace openURL:self.url];
    }
}

- (void)openGameByItself {
    if (![[self options] containsObject:@"--no-browser"]) {
        [self openGame:nil];
    }
}

- (void)mainAction:(id)sender {
    if (self.state == GameFailed) {
        [self showLog:sender];
    } else {
        [self openGame:sender];
    }
}

- (void)showLog:(id)sender {
    (void)sender;
    if (self.logPath.length) {
        [NSWorkspace.sharedWorkspace activateFileViewerSelectingURLs:@[[NSURL fileURLWithPath:self.logPath]]];
    }
}

- (void)openGuide:(id)sender {
    (void)sender;
    NSString *guide = [NSBundle.mainBundle objectForInfoDictionaryKey:@"PPGuideURL"];
    [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:guide]];
}

- (BOOL)validateMenuItem:(NSMenuItem *)item {
    if (item.action == @selector(openGame:)) {
        return self.state == GameRunning;
    }
    if (item.action == @selector(showLog:)) {
        return self.logPath.length > 0;
    }
    return YES;
}

- (NSMenu *)applicationDockMenu:(NSApplication *)sender {
    (void)sender;
    NSMenu *menu = [NSMenu new];
    [menu addItemWithTitle:T(@"Open in your browser") action:@selector(openGame:) keyEquivalent:@""].target = self;
    return menu;
}

// ---------------------------------------------------------------- the window
- (NSTextField *)labelOf:(CGFloat)size weight:(NSFontWeight)weight color:(NSColor *)color {
    NSTextField *label = [NSTextField wrappingLabelWithString:@""];
    label.font = [NSFont systemFontOfSize:size weight:weight];
    label.textColor = color;
    label.alignment = NSTextAlignmentCenter;
    label.selectable = NO;
    label.preferredMaxLayoutWidth = kWidth - 64;
    [label.widthAnchor constraintLessThanOrEqualToConstant:kWidth - 64].active = YES;
    return label;
}

- (ColorButton *)buttonFilled:(int)fill pressed:(int)pressed action:(SEL)action {
    ColorButton *button = [ColorButton buttonWithTitle:@"" target:self action:action];
    button.bordered = NO;
    button.fill = Color(fill);
    button.pressed = Color(pressed);
    [button.widthAnchor constraintEqualToConstant:kWidth - 64].active = YES;
    [button.heightAnchor constraintEqualToConstant:40].active = YES;
    return button;
}

- (void)title:(NSButton *)button as:(NSString *)title color:(int)color {
    button.attributedTitle = [[NSAttributedString alloc] initWithString:title attributes:@{
        NSFontAttributeName: [NSFont systemFontOfSize:15 weight:NSFontWeightSemibold], NSForegroundColorAttributeName: Color(color),
    }];
}

- (void)buildWindow {
    NSColor *night = Color(0x0B1A45), *flood = Color(0xF3F6FF), *haze = Color(0xA8B8E0), *amber = Color(0xFFB81C);
    self.window = [[NSWindow alloc]
        initWithContentRect:NSMakeRect(0, 0, kWidth, 200)
                  styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
                            | NSWindowStyleMaskFullSizeContentView
                    backing:NSBackingStoreBuffered
                      defer:NO];
    self.window.title = @"PicturePlayoff";
    self.window.titleVisibility = NSWindowTitleHidden;
    self.window.titlebarAppearsTransparent = YES;
    self.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    self.window.backgroundColor = night;
    self.window.movableByWindowBackground = YES;
    self.window.releasedWhenClosed = NO;
    self.window.delegate = self;

    NSImageView *icon = [NSImageView imageViewWithImage:[NSImage imageNamed:NSImageNameApplicationIcon]];
    [icon.widthAnchor constraintEqualToConstant:64].active = YES;
    [icon.heightAnchor constraintEqualToConstant:64].active = YES;
    NSDictionary *bold = @{NSFontAttributeName: [NSFont systemFontOfSize:28 weight:NSFontWeightBold]};
    NSMutableAttributedString *name = [[NSMutableAttributedString alloc] initWithString:@"PicturePlayoff" attributes:bold];
    [name addAttribute:NSForegroundColorAttributeName value:flood range:NSMakeRange(0, 7)];
    [name addAttribute:NSForegroundColorAttributeName value:amber range:NSMakeRange(7, 7)];
    NSStackView *head = [NSStackView stackViewWithViews:@[icon, [NSTextField labelWithAttributedString:name]]];
    head.spacing = 8;

    self.status = [self labelOf:16 weight:NSFontWeightSemibold color:flood];
    self.code = [NSImageView new];
    self.code.accessibilityLabel = T(@"The code players scan to join");
    self.codeBox = [NSView new];
    self.codeBox.wantsLayer = YES;
    self.codeBox.layer.backgroundColor = NSColor.whiteColor.CGColor;
    self.codeBox.layer.cornerRadius = 12;
    self.code.translatesAutoresizingMaskIntoConstraints = NO;
    [self.codeBox addSubview:self.code];
    [NSLayoutConstraint activateConstraints:@[
        [self.code.topAnchor constraintEqualToAnchor:self.codeBox.topAnchor constant:18],
        [self.code.bottomAnchor constraintEqualToAnchor:self.codeBox.bottomAnchor constant:-18],
        [self.code.leadingAnchor constraintEqualToAnchor:self.codeBox.leadingAnchor constant:18],
        [self.code.trailingAnchor constraintEqualToAnchor:self.codeBox.trailingAnchor constant:-18],
    ]];
    self.address = [self labelOf:19 weight:NSFontWeightBold color:amber];
    self.address.selectable = YES;
    self.hint = [self labelOf:13 weight:NSFontWeightRegular color:haze];
    self.mainButton = [self buttonFilled:0xFFB81C pressed:0xE59A00 action:@selector(mainAction:)];
    self.mainButton.keyEquivalent = @"\r";
    self.stopButton = [self buttonFilled:0x183274 pressed:0x26468F action:@selector(terminate:)];
    self.stopButton.target = NSApp;
    [self title:self.stopButton as:T(@"Stop PicturePlayoff") color:0xF3F6FF];
    self.note = [self labelOf:12 weight:NSFontWeightRegular color:haze];
    self.note.stringValue = T(@"Closing this window stops the game.");

    self.stack = [NSStackView stackViewWithViews:@[
        head, self.status, self.codeBox, self.address, self.hint, self.mainButton, self.stopButton, self.note
    ]];
    self.stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    self.stack.alignment = NSLayoutAttributeCenterX;
    self.stack.spacing = 12;
    self.stack.edgeInsets = NSEdgeInsetsMake(36, 32, 24, 32);
    [self.stack setCustomSpacing:20 afterView:self.hint];
    [self.stack setCustomSpacing:8 afterView:self.codeBox];
    [self.stack setCustomSpacing:8 afterView:self.address];
    [self.stack.widthAnchor constraintEqualToConstant:kWidth].active = YES;
    self.stack.wantsLayer = YES;
    self.stack.layer.backgroundColor = night.CGColor;
    self.window.contentView = self.stack;
}

- (void)become:(GameState)state {
    self.state = state;
    BOOL running = state == GameRunning, failed = state == GameFailed;
    self.status.stringValue = @[
        T(@"PicturePlayoff is starting…"), T(@"PicturePlayoff is running"), T(@"Stopping…"),
        self.url ? T(@"PicturePlayoff has stopped") : T(@"PicturePlayoff couldn't start"),
    ][(NSUInteger)state];
    self.status.textColor = running ? Color(0x3BE38B) : Color(0xF3F6FF);
    self.codeBox.hidden = self.address.hidden = !running || self.address.stringValue.length == 0;
    self.hint.hidden = !(running || failed);
    self.mainButton.hidden = !(running || (failed && self.logPath.length));
    self.stopButton.hidden = self.note.hidden = !running;
    [self title:self.mainButton as:failed ? T(@"Show the log") : T(@"Open in your browser") color:0x0B1A45];
    // The window follows its content, from its top edge.
    [self.stack layoutSubtreeIfNeeded];
    NSRect frame = [self.window frameRectForContentRect:NSMakeRect(0, 0, kWidth, self.stack.fittingSize.height)];
    frame.origin = NSMakePoint(NSMinX(self.window.frame), NSMaxY(self.window.frame) - NSHeight(frame));
    [self.window setFrame:frame display:YES animate:self.window.isVisible];
}

- (void)showAddress:(NSString *)join {
    self.address.stringValue = join ?: @"";
    if (join.length == 0) {
        self.hint.stringValue = T(@"This computer isn't on a network, so nobody else can join yet.");
        return;
    }
    self.hint.stringValue = T(@"Players scan this code, or type the address in their browser. They need the same Wi-Fi as this computer.");
    CIFilter *generator = [CIFilter filterWithName:@"CIQRCodeGenerator"];
    [generator setValue:[join dataUsingEncoding:NSUTF8StringEncoding] forKey:@"inputMessage"];
    [generator setValue:@"M" forKey:@"inputCorrectionLevel"];
    CIImage *small = generator.outputImage;
    CGFloat side = small.extent.size.width;
    if (side <= 0) {
        return;
    }
    CGFloat zoom = MAX(2, floor(176 / side));  // whole points per square, so its edges stay sharp
    CIImage *big = [small imageByApplyingTransform:CGAffineTransformMakeScale(zoom * 2, zoom * 2)];  // for Retina
    CGImageRef drawn = [[CIContext context] createCGImage:big fromRect:big.extent];
    self.code.image = [[NSImage alloc] initWithCGImage:drawn size:NSMakeSize(side * zoom, side * zoom)];
    CGImageRelease(drawn);
}

// ------------------------------------------------------------------ the menus
- (NSMenu *)addMenu:(NSString *)title to:(NSMenu *)bar {
    NSMenuItem *item = [bar addItemWithTitle:title action:nil keyEquivalent:@""];
    item.submenu = [[NSMenu alloc] initWithTitle:title];
    return item.submenu;
}

- (void)buildMenu {
    NSMenu *bar = [NSMenu new];
    NSMenu *app = [self addMenu:@"PicturePlayoff" to:bar];
    [app addItemWithTitle:T(@"About PicturePlayoff") action:@selector(orderFrontStandardAboutPanel:) keyEquivalent:@""];
    [app addItem:NSMenuItem.separatorItem];
    [app addItemWithTitle:T(@"Hide PicturePlayoff") action:@selector(hide:) keyEquivalent:@"h"];
    [app addItemWithTitle:T(@"menu|Hide others") action:@selector(hideOtherApplications:) keyEquivalent:@"h"].keyEquivalentModifierMask =
        NSEventModifierFlagCommand | NSEventModifierFlagOption;
    [app addItemWithTitle:T(@"menu|Show all") action:@selector(unhideAllApplications:) keyEquivalent:@""];
    [app addItem:NSMenuItem.separatorItem];
    [app addItemWithTitle:T(@"Quit PicturePlayoff") action:@selector(terminate:) keyEquivalent:@"q"];

    NSMenu *file = [self addMenu:T(@"menu|File") to:bar];
    [file addItemWithTitle:T(@"Open in your browser") action:@selector(openGame:) keyEquivalent:@"o"].target = self;
    [file addItem:NSMenuItem.separatorItem];
    [file addItemWithTitle:T(@"Close") action:@selector(performClose:) keyEquivalent:@"w"];

    NSMenu *edit = [self addMenu:T(@"menu|Edit") to:bar];  // for the address
    [edit addItemWithTitle:T(@"menu|Copy") action:@selector(copy:) keyEquivalent:@"c"];
    [edit addItemWithTitle:T(@"menu|Select all") action:@selector(selectAll:) keyEquivalent:@"a"];

    NSMenu *window = [self addMenu:T(@"menu|Window") to:bar];
    [window addItemWithTitle:T(@"menu|Minimize") action:@selector(performMiniaturize:) keyEquivalent:@"m"];

    NSMenu *help = [self addMenu:T(@"Help") to:bar];
    if ([[NSBundle.mainBundle objectForInfoDictionaryKey:@"PPGuideURL"] length]) {
        [help addItemWithTitle:T(@"Player's guide") action:@selector(openGuide:) keyEquivalent:@""].target = self;
    }
    [help addItemWithTitle:T(@"Show the log") action:@selector(showLog:) keyEquivalent:@""].target = self;

    NSApp.mainMenu = bar;
    NSApp.windowsMenu = window;
    NSApp.helpMenu = help;
}

@end

int main(void) {
    @autoreleasepool {
        static Game *game;  // the app only borrows its delegate
        game = [Game new];
        NSApplication *app = NSApplication.sharedApplication;
        app.activationPolicy = NSApplicationActivationPolicyRegular;
        app.delegate = game;
        [app run];
    }
    return 0;
}
