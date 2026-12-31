// The finger of ReproOwl on an iPhone or iPad: a UI test that never ends, takes one JSON command per connection and
// answers with one line. It works from outside the game, so the game needs no code for it. The event classes are
// Apple's own, private ones of XCTest (WebDriverAgent uses the same).
#import <XCTest/XCTest.h>
#import <arpa/inet.h>
#import <netinet/tcp.h>
#import <sys/socket.h>

@interface XCPointerEventPath : NSObject
- (instancetype)initForTouchAtPoint:(CGPoint)point offset:(NSTimeInterval)offset;
- (void)moveToPoint:(CGPoint)point atOffset:(NSTimeInterval)offset;
- (void)liftUpAtOffset:(NSTimeInterval)offset;
@end
@interface XCSynthesizedEventRecord : NSObject
- (instancetype)initWithName:(NSString *)name interfaceOrientation:(NSInteger)orientation;
- (void)addPointerEventPath:(XCPointerEventPath *)path;
@end
@interface NSObject (Synthesizer)
- (void)synthesizeEvent:(XCSynthesizedEventRecord *)event completion:(void (^)(BOOL done, NSError *error))completion;
@end
@interface XCUIDevice (Synthesizer)
@property(readonly) id eventSynthesizer;
@end

@interface XCUIApplication (Held)
@property(readonly) NSInteger interfaceOrientation;
@end

@interface Hand : XCTestCase
@end

@implementation Hand

// fingers: [[{t, x, y}, ...], ...]: one list per press, in seconds and in points of the screen held upright.
// Presses that overlap in time go out together; the others each at its own moment, so a rhythm keeps its beat.
- (NSString *)touch:(NSArray *)fingers {
    NSMutableArray<NSMutableArray *> *groups = [NSMutableArray array];
    double over = -1;
    for (NSArray *path in fingers) {
        double from = [path.firstObject[@"t"] doubleValue], to = [path.lastObject[@"t"] doubleValue];
        if (!groups.count || from > over)
            [groups addObject:[NSMutableArray array]];
        [groups.lastObject addObject:path];
        over = MAX(over, to);
    }
    __block NSString *problem = nil;
    NSDate *began = NSDate.date;
    NSMutableArray *refused = [NSMutableArray array];
    __block NSInteger open = 0;
    BOOL (^calm)(double) = ^BOOL(double patience) {  // until every press sent so far is over
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:patience];
        while (true) {
            @synchronized(refused) {
                if (open == 0)
                    return YES;
            }
            if (end.timeIntervalSinceNow < 0)
                return NO;
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.004]];
        }
    };
    void (^send)(XCSynthesizedEventRecord *) = ^(XCSynthesizedEventRecord *record) {
        @synchronized(refused) {
            open++;
        }
        [[XCUIDevice sharedDevice].eventSynthesizer synthesizeEvent:record
                                                         completion:^(BOOL ok, NSError *error) {
                                                             @synchronized(refused) {
                                                                 NSString *why =
                                                                     error.localizedDescription ?: @"refused";
                                                                 if (!ok && [why containsString:@"one gesture"])
                                                                     [refused addObject:record];
                                                                 else if (!ok)
                                                                     problem = why;
                                                                 open--;
                                                             }
                                                         }];
    };
    // A press sent before the last one is over may be refused. Only that one is sent again, and from then on each waits
    // for the one before: a little late is better than lost.
    BOOL (^again)(void) = ^BOOL {
        for (int n = 0; n < 40; n++) {
            if (!calm(10))
                return NO;
            XCSynthesizedEventRecord *record = nil;
            @synchronized(refused) {
                if ((record = refused.firstObject))
                    [refused removeObjectAtIndex:0];
            }
            if (!record)
                return YES;
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.05 * MIN(n, 6)]];
            send(record);
        }
        return NO;
    };
    BOOL careful = NO;
    for (NSArray *group in groups) {
        double start = [[group.firstObject firstObject][@"t"] doubleValue], wait = start + began.timeIntervalSinceNow;
        if (wait > 0)
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:wait]];
        @synchronized(refused) {
            careful = careful || refused.count;
        }
        if (careful && !again())
            return @"timeout";
        XCSynthesizedEventRecord *record = [[NSClassFromString(@"XCSynthesizedEventRecord") alloc] initWithName:@"owl"
                                                                                           interfaceOrientation:1];
        for (NSArray *path in group) {
            XCPointerEventPath *finger = nil;
            for (NSDictionary *p in path) {
                CGPoint at = CGPointMake([p[@"x"] doubleValue], [p[@"y"] doubleValue]);
                double t = [p[@"t"] doubleValue] - start;
                if (finger)
                    [finger moveToPoint:at atOffset:t];
                else
                    finger = [[NSClassFromString(@"XCPointerEventPath") alloc] initForTouchAtPoint:at offset:t];
            }
            [finger liftUpAtOffset:[path.lastObject[@"t"] doubleValue] - start];
            [record addPointerEventPath:finger];
        }
        send(record);
    }
    double left = MAX(0, over + began.timeIntervalSinceNow);
    if (!calm(left + 10) || !again())
        return @"timeout";
    left = over + began.timeIntervalSinceNow;
    if (left > 0)
        [NSThread sleepForTimeInterval:left];
    return problem;
}

- (NSDictionary *)answer:(NSDictionary *)ask {
    NSString *op = ask[@"op"];
    if ([op isEqual:@"touch"]) {
        NSString *problem = [self touch:ask[@"fingers"]];
        return problem ? @{@"error" : problem} : @{@"ok" : @YES};
    }
    if ([op isEqual:@"size"]) {
        CGSize size = [[XCUIApplication alloc] initWithBundleIdentifier:@"com.apple.springboard"].frame.size;
        return @{@"width" : @(MIN(size.width, size.height)), @"height" : @(MAX(size.width, size.height))};
    }
    if ([op isEqual:@"home"]) {
        [[XCUIDevice sharedDevice] pressButton:XCUIDeviceButtonHome];
        return @{@"ok" : @YES};
    }
    if ([op isEqual:@"turn"]) {
        [XCUIDevice sharedDevice].orientation = [ask[@"to"] integerValue];
        return @{@"ok" : @YES};
    }
    if ([op isEqual:@"state"]) {  // 1 not running, 2 suspended, 3 background, 4 foreground
        XCUIApplication *app = [[XCUIApplication alloc] initWithBundleIdentifier:ask[@"app"]];
        return @{
            @"state" : @(app.state),
            @"orientation" : @(app.state == 4 && [ask[@"held"] boolValue] ? app.interfaceOrientation : 0)
        };
    }
    if ([op isEqual:@"alert"]) {  // what the system itself asks on top of the game: permissions, sign in, updates
        XCUIElement *alert =
            [[XCUIApplication alloc] initWithBundleIdentifier:@"com.apple.springboard"].alerts.firstMatch;
        if (!alert.exists)
            return @{@"alert" : [NSNull null]};
        NSMutableArray *buttons = [NSMutableArray array];
        for (XCUIElement *b in alert.buttons.allElementsBoundByIndex) [buttons addObject:b.label ?: @""];
        NSString *title = alert.label ?: @"";
        if (ask[@"press"])
            [alert.buttons[ask[@"press"]] tap];
        return @{@"alert" : @{@"title" : title, @"buttons" : buttons}};
    }
    return @{@"error" : @"unknown op"};
}

- (void)testServe {
    self.continueAfterFailure = YES;
    int port = [NSProcessInfo.processInfo.environment[@"OWL_PORT"] intValue], one = 1;
    int server = socket(AF_INET, SOCK_STREAM, 0);
    setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in here = {
        .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    XCTAssertEqual(bind(server, (struct sockaddr *)&here, sizeof here), 0);
    listen(server, 4);
    NSString *secret = NSProcessInfo.processInfo.environment[@"OWL_TOKEN"];
    while (true) {
        @autoreleasepool {
            int c = accept(server, NULL, NULL);
            if (c < 0)
                continue;
            struct timeval patience = {.tv_sec = 5};
            setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &patience, sizeof patience);
            setsockopt(c, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one);
            NSMutableData *said = [NSMutableData data];
            char buffer[8192];
            ssize_t n;
            while ((n = recv(c, buffer, sizeof buffer, 0)) > 0) {
                [said appendBytes:buffer length:n];
                if (buffer[n - 1] == '\n')
                    break;
            }
            NSDictionary *ask = said.length ? [NSJSONSerialization JSONObjectWithData:said options:0 error:nil] : nil,
                         *reply;
            BOOL mine = [ask isKindOfClass:NSDictionary.class] && [ask[@"token"] isEqual:secret];
            if (!mine)
                reply = @{@"error" : @"not for you"};
            else if ([ask[@"op"] isEqual:@"quit"]) {
                close(c);
                break;
            } else
                @try {
                    reply = [self answer:ask];
                } @catch (NSException *e) {
                    reply = @{@"error" : e.reason ?: e.name};
                }
            NSMutableData *out = [[NSJSONSerialization dataWithJSONObject:reply options:0 error:nil] mutableCopy];
            [out appendBytes:"\n" length:1];
            send(c, out.bytes, out.length, 0);
            close(c);
        }
    }
    close(server);
}
@end
