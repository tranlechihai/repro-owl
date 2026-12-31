// Mango Farm: a small game about picking mangos and planting trees. It exists to measure ReproOwl.
// Building with -DFAULTS=1 plants six known faults:
//   1. Buying without enough coins takes the balance below zero.
//   2. The Sound switch does nothing.
//   3. The title of the shop is cut off.
//   4. Opening the daily gift a second time crashes the game.
//   5. Coins are gone after the game is closed and opened again.
//   6. A white flash appears for a moment when a tree is planted.
#import <UIKit/UIKit.h>
#ifndef FAULTS
#define FAULTS 0
#endif
@interface Farm : UIViewController
@end
@implementation Farm {
    UILabel *_coins, *_note;
    UIView *_box;
    long _money, _trees, _picked;
    BOOL _gift, _sound;
    NSTimer *_tick;
}
- (UIColor *)rgb:(int)c {
    return [UIColor colorWithRed:(c >> 16) / 255. green:(c >> 8 & 255) / 255. blue:(c & 255) / 255. alpha:1];
}
- (UILabel *)text:(NSString *)t at:(CGRect)r size:(CGFloat)s on:(UIView *)v {
    UILabel *l = [[UILabel alloc] initWithFrame:r];
    l.text = t;
    l.font = [UIFont systemFontOfSize:s weight:UIFontWeightHeavy];
    l.textColor = UIColor.whiteColor;
    l.textAlignment = NSTextAlignmentCenter;
    l.numberOfLines = 2;
    [v addSubview:l];
    return l;
}
- (UIButton *)button:(NSString *)t at:(CGRect)r color:(int)c on:(UIView *)v does:(SEL)a {
    UIButton *b = [UIButton buttonWithType:UIButtonTypeCustom];
    b.frame = r;
    b.backgroundColor = [self rgb:c];
    b.layer.cornerRadius = 14;
    [b setTitle:t forState:0];
    b.titleLabel.font = [UIFont systemFontOfSize:20 weight:UIFontWeightHeavy];
    [b addTarget:self action:a forControlEvents:UIControlEventTouchUpInside];
    [v addSubview:b];
    return b;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    NSUserDefaults *d = NSUserDefaults.standardUserDefaults;
    _money = FAULTS ? 20 : [d objectForKey:@"money"] ? [d integerForKey:@"money"] : 20;
    _trees = [d integerForKey:@"trees"];
    _sound = YES;
    _gift = [d boolForKey:@"gift"];
    CGFloat w = UIScreen.mainScreen.bounds.size.width, h = UIScreen.mainScreen.bounds.size.height;
    CAGradientLayer *g = [CAGradientLayer layer];
    g.frame = CGRectMake(0, 0, w, h);
    g.colors = @[ (id)[self rgb:0x2f7fb5].CGColor, (id)[self rgb:0x2f7a3c].CGColor ];
    [self.view.layer addSublayer:g];
    [self text:@"MANGO FARM" at:CGRectMake(20, 80, w - 40, 50) size:38 on:self.view];
    _coins = [self text:@"" at:CGRectMake(20, 140, w - 40, 30) size:22 on:self.view];
    _note = [self text:@"Pick mangos, sell them, plant trees" at:CGRectMake(20, 176, w - 40, 48) size:16 on:self.view];
    [self button:@"PICK A MANGO  +1"
              at:CGRectMake(w / 2 - 130, h * .42, 260, 110)
           color:0xd9822b
              on:self.view
            does:@selector(pick)];
    [self button:@"SHOP" at:CGRectMake(24, h - 190, w / 2 - 34, 60) color:0x7a3fa0 on:self.view does:@selector(shop)];
    [self button:@"SETTINGS"
              at:CGRectMake(w / 2 + 10, h - 190, w / 2 - 34, 60)
           color:0x44566c
              on:self.view
            does:@selector(settings)];
    [self button:@"DAILY GIFT" at:CGRectMake(24, h - 115, w - 48, 60) color:0xb5303f on:self.view does:@selector(gift)];
    _tick = [NSTimer scheduledTimerWithTimeInterval:5
                                            repeats:YES
                                              block:^(NSTimer *t) {
                                                  self->_money += self->_trees;
                                                  [self show];
                                              }];
    [self show];
}
- (void)show {
    _coins.text = [NSString stringWithFormat:@"Coins: %ld    Trees: %ld", _money, _trees];
    NSUserDefaults *d = NSUserDefaults.standardUserDefaults;
    if (!FAULTS)
        [d setInteger:_money forKey:@"money"];
    [d setInteger:_trees forKey:@"trees"];
}
- (void)pick {
    _money++;
    _picked++;
    _note.text = [NSString stringWithFormat:@"Mangos picked: %ld", _picked];
    [self show];
}
- (UIView *)open:(NSString *)title {
    [_box removeFromSuperview];
    CGFloat w = self.view.bounds.size.width, h = self.view.bounds.size.height;
    UIView *dim = [[UIView alloc] initWithFrame:self.view.bounds];
    dim.backgroundColor = [UIColor colorWithWhite:0 alpha:.6];
    [self.view addSubview:dim];
    _box = dim;
    UIView *p = [[UIView alloc] initWithFrame:CGRectMake(24, h * .24, w - 48, 380)];
    p.backgroundColor = [self rgb:0x274156];
    p.layer.cornerRadius = 20;
    [dim addSubview:p];
    UILabel *t = [self text:title at:CGRectMake(16, 16, w - 80, 40) size:28 on:p];
    if (FAULTS && [title hasPrefix:@"FARM"]) {
        t.frame = CGRectMake(w / 2 - 24 - 75, 22, 150, 20);
        t.numberOfLines = 1;
        t.lineBreakMode = NSLineBreakByClipping;
        t.clipsToBounds = YES;
    }
    [self button:@"CLOSE" at:CGRectMake((w - 48) / 2 - 80, 306, 160, 54) color:0x44566c on:p does:@selector(close)];
    return p;
}
- (void)close {
    [_box removeFromSuperview];
    _box = nil;
}
- (void)shop {
    UIView *p = [self open:@"FARM SHOP"];
    CGFloat w = p.bounds.size.width;
    [self text:@"A tree earns 1 coin every 5 seconds" at:CGRectMake(16, 66, w - 32, 40) size:15 on:p];
    [self button:@"MANGO TREE   15 coins" at:CGRectMake(20, 120, w - 40, 62) color:0x2f8f4e on:p does:@selector(tree)];
    [self button:@"GOLDEN TREE   100 coins"
              at:CGRectMake(20, 200, w - 40, 62)
           color:0xb58a1b
              on:p
            does:@selector(gold)];
}
- (void)buy:(long)cost trees:(long)n {
    if (_money < cost && !FAULTS) {
        _note.text = @"Not enough coins";
        [self close];
        return;
    }
    _money -= cost;
    _trees += n;
    _note.text = n > 1 ? @"A golden tree is growing" : @"A new tree is growing";
    [self show];
    [self close];
    if (FAULTS) {
        UIView *f = [[UIView alloc] initWithFrame:self.view.bounds];
        f.backgroundColor = UIColor.whiteColor;
        [self.view addSubview:f];
        dispatch_after(dispatch_time(0, 40 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            [f removeFromSuperview];
        });
    }
}
- (void)tree {
    [self buy:15 trees:1];
}
- (void)gold {
    [self buy:100 trees:10];
}
- (void)settings {
    UIView *p = [self open:@"SETTINGS"];
    CGFloat w = p.bounds.size.width;
    UIButton *b = [self button:_sound ? @"SOUND: ON" : @"SOUND: OFF"
                            at:CGRectMake(20, 110, w - 40, 62)
                         color:0x2f8f4e
                            on:p
                          does:@selector(sound:)];
    b.tag = 1;
    [self text:@"Mango Farm 1.0" at:CGRectMake(16, 220, w - 32, 30) size:15 on:p];
}
- (void)sound:(UIButton *)b {
    if (FAULTS)
        return;
    _sound = !_sound;
    [b setTitle:_sound ? @"SOUND: ON" : @"SOUND: OFF" forState:0];
    b.backgroundColor = [self rgb:_sound ? 0x2f8f4e : 0x8f3b3b];
}
- (void)gift {
    if (_gift && FAULTS) {
        NSArray *left = @[];
        _note.text = left[1];
    }
    if (_gift) {
        _note.text = @"Come back tomorrow for another gift";
        return;
    }
    _gift = YES;
    [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"gift"];
    _money += 10;
    _note.text = @"Your gift: 10 coins";
    [self show];
}
- (BOOL)prefersStatusBarHidden {
    return YES;
}
@end
@interface App : UIResponder <UIApplicationDelegate>
@property(nonatomic, strong) UIWindow *window;
@end
@implementation App
- (BOOL)application:(UIApplication *)a didFinishLaunchingWithOptions:(NSDictionary *)o {
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    self.window.rootViewController = [Farm new];
    [self.window makeKeyAndVisible];
    return YES;
}
@end
int main(int c, char **v) {
    @autoreleasepool {
        return UIApplicationMain(c, v, nil, @"App");
    }
}
