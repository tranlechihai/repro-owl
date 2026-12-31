"""
Small games of several kinds that speak protocol v1, each with faults that can be planted (--reproowl-fault) and a clean version full of
things that only look like faults. They run on a real clock, keep a save, and show the runner only what a player sees: words and buttons.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import websockets

arg = lambda name, default="": sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
BUG, SAVE = arg("--reproowl-fault"), Path(arg("--save", "save.json"))


class Game:
    def __init__(self):
        self.screen, self.logs, self.float, self.until, self.device = "Menu", [], "", 0, "Tall"
        self.kept = json.loads(SAVE.read_text()) if SAVE.exists() else {}

    def save(self, **what):
        self.kept |= what
        SAVE.write_text(json.dumps(self.kept))

    def pop(self, text, seconds=1.0):
        self.float, self.until = text, time.monotonic() + seconds

    def tick(self, dt):
        pass

    def away(self):
        pass

    def pieces(self):
        return []

    def faults(self):
        return []

    def fail(self, text):
        self.logs.append(text)


def short(n):
    return f"{n:.0f}" if n < 1000 else f"{n / 1000:.1f}K"


class Idle(Game):
    """A mine that earns by itself: money on a clock, upgrades, a daily gift, offline income."""

    def __init__(self):
        super().__init__()
        self.coins, self.rate, self.level, self.gift = (
            self.kept.get("coins", 50),
            self.kept.get("rate", 1),
            self.kept.get("level", 1),
            self.kept.get("gift", True),
        )
        self.screen, self.broken, self.loading = "Mine", False, time.monotonic() + 1.5

    def tick(self, dt):
        self.coins += self.rate * dt
        self.save(coins=0 if BUG == "lost" else self.coins, rate=self.rate, level=self.level, gift=self.gift)

    def texts(self):
        shown = self.coins if time.monotonic() > self.loading else self.coins * 0.3  # counts up while it loads
        return {
            "HUD/Coins": "Coins: NaN" if self.broken else f"Coins: {short(shown)}",
            "HUD/Rate": f"+{self.rate}/s",
            "HUD/Mode": "Infinity Mode",
            "HUD/Weather": "Temperature: -5°",
            "HUD/Timer": f"Next boost 00:{int(time.monotonic()) % 60:02d}",
            **(
                {"Shop/Offer": "Buy {0} gems" if BUG == "raw" else "Buy 20 gems", "Shop/Price": "Price -20% today"}
                if self.screen == "Shop"
                else {"Mine/Level": f"Mine level {self.level}"}
            ),
        }

    def buttons(self):
        return (
            {"Back": "Back", "Offer": "Get offer"}
            if self.screen == "Shop"
            else {
                "Dig": "Dig",
                "Upgrade": f"Upgrade ({self.level * 40})",
                "Shop": "Shop",
                **({"DailyGift": "Claim 100"} if self.gift else {}),
            }
        )

    def press(self, b):
        if b in ("Shop", "Back"):
            self.screen = "Shop" if b == "Shop" else "Mine"
        elif b == "Dig":
            self.coins += 5
        elif b == "Upgrade":
            price = self.level * 40
            if self.coins >= price or BUG == "negative":
                self.coins -= price * (2 if BUG == "price" else 1)
                self.level, self.rate = self.level + 1, self.rate + 1
                self.pop(f"-{price}")
                self.broken = BUG == "nan" and self.level > 3
            else:
                self.pop("Not enough coins")
        elif b == "DailyGift":
            self.coins += 100
            self.gift_presses = getattr(self, "gift_presses", 0) + 1
            if BUG != "double" or self.gift_presses > 1:
                self.gift = False
        elif b == "Offer":
            self.pop("Offer not available now", 2)


class Puzzle(Game):
    """Tap pairs off a board before the moves run out. Levels, winning, losing, trying again."""

    def __init__(self):
        super().__init__()
        self.level = self.kept.get("level", 1)
        self.deal()
        self.screen = "Menu"

    def deal(self):
        self.board, self.moves, self.won, self.screen = (
            [k % 3 for k in range(6)],
            9 if self.level < 3 else 7,
            0,
            "Board",
        )
        self.first = None

    def tick(self, dt):
        if self.won and time.monotonic() - self.won > 5 and self.screen == "Board":  # fireworks first, then the button
            self.screen = "Won"

    def texts(self):
        if self.screen == "Menu":
            return {"Menu/Title": "Pair Up", "Menu/Level": f"Level {self.level}"}
        return {
            "HUD/Level": f"Level {self.level}",
            "HUD/Moves": f"Moves: {self.moves}",
            **(
                {"Panel/Text": "You win!" if self.screen == "Won" else "Out of moves"}
                if self.screen in ("Won", "Lost")
                else {}
            ),
        }

    def buttons(self):
        return {
            "Menu": {"Play": "Play"},
            "Board": {"PauseGame": "II"},
            "Pause": {"Resume": "Resume", "Home": "Home"},
            "Won": {"Next": "Next level"},
            "Lost": {"Retry": "Try again"},
        }[self.screen]

    def pieces(self):
        stopped = self.screen != "Board" or self.won or self.moves <= 0 and BUG != "negative"
        return [] if stopped and BUG != "stuck" else [f"Tile{k}" for k, v in enumerate(self.board) if v is not None]

    def press(self, b):
        if b == "Play" or b == "Retry":
            self.deal()
        elif b == "Next":
            if BUG == "crash":
                os._exit(139)
            self.deal()
        elif b in ("PauseGame", "Resume", "Home"):
            if self.moves > 0:
                self.screen = {"PauseGame": "Pause", "Resume": "Board", "Home": "Menu"}[b]
        elif b.startswith("Tile") and not self.won and (self.moves > 0 or BUG == "negative"):
            k = int(b[4:])
            self.moves -= 1
            if self.first is not None and self.first != k and self.board[self.first] == self.board[k]:
                self.board[k] = self.board[self.first] = None
                self.first = None
            else:
                self.first = k
            if not any(v is not None for v in self.board):
                self.won, self.level = time.monotonic(), self.level + (0 if BUG == "nolevel" else 1)
                self.save(level=1 if BUG == "lost" else self.level)
            elif self.moves <= 0 and BUG not in ("stuck", "negative"):
                self.screen = "Lost"


class Shooter(Game):
    """Lives, ammo, waves on a clock, a pause menu. A phone call pauses it."""

    def __init__(self):
        super().__init__()
        self.lives, self.ammo, self.score, self.paused, self.t = 5, 6, 0, False, 0

    def tick(self, dt):
        if self.screen == "Game" and not self.paused:
            self.t += dt
            self.score += dt * 2
            if self.t > 12 and self.lives > 0:
                self.t, self.lives = 0, self.lives - 1
                self.pop("-1", 0.8)
                if self.lives == 0:
                    self.screen = "Over"

    def away(self):
        if self.screen == "Game":
            if BUG == "interrupt":
                self.lives = max(1, self.lives - 1)
            else:
                self.paused = True

    def texts(self):
        if self.screen == "Menu":
            return {
                "Menu/Title": "Last Stand",
                "Menu/Tip": "TAP_TO_START_HINT" if BUG == "key" else "Tap play to start",
            }
        return {
            "HUD/Lives": f"Lives: {self.lives}",
            "HUD/Ammo": f"Ammo {self.ammo}/6",
            "HUD/Bullets": f"Bullets: {self.ammo}",
            "HUD/Score": f"Score {self.score:.0f}",
            **({"Over/Text": "Game over"} if self.screen == "Over" else {}),
        }

    def buttons(self):
        if self.screen == "Menu":
            return {"Play": "Play"}
        if self.screen == "Over":
            return {"Again": "Play again"}
        return (
            {"Resume": "Resume", "Settings": "Settings"}
            if self.paused
            else {"Fire": "Fire", "Reload": "Reload", "PauseGame": "II"}
        )

    def press(self, b):
        if b in ("Play", "Again"):
            self.screen, self.lives, self.ammo, self.score, self.t = "Game", 5, 6, 0, 0
        elif b == "Fire":
            if self.ammo > 0 or BUG == "negative":
                self.ammo -= 1
                self.score += 0 if BUG == "score" else 10
            else:
                self.pop("Reload!")
        elif b == "Reload":
            self.ammo = 6
        elif b in ("PauseGame", "Resume"):
            self.paused = b == "PauseGame"
        elif b == "Settings":
            if BUG == "exception":
                self.fail("NullReferenceException: Object reference not set to an instance of an object")
            self.pop("Sound on", 2)


class Story(Game):
    """Lines, choices and a purse: a visual novel with a card shop."""

    def __init__(self):
        super().__init__()
        self.page, self.gems, self.chapter = 0, self.kept.get("gems", 30), self.kept.get("chapter", 1)
        self.prize = False

    def texts(self):
        words = {
            "Menu": "Night Train",
            "Line": ["The train stops.", "Someone knocks.", "Do you open the door?"][min(self.page, 2)],
            "Choice": "Do you open the door?",
            "Door": "It is the conductor.",
            "Dark": "You wait in the dark.",
            "End": "End of chapter",
        }
        return {
            "Box/Line": "null" if BUG == "null" and self.screen == "Door" else words[self.screen],
            "HUD/Gems": f"Gems: {self.gems}",
            "HUD/Chapter": f"Chapter {self.chapter}",
        }

    def buttons(self):
        return {
            "Menu": {"Start": "Start"},
            "Line": {"Continue": "..."},
            "Choice": {"Open": "Open", "Stay": "Stay quiet"},
            "Door": {"Continue": "..."},
            "Dark": {"Continue": "..."},
            "End": {"Collect": "Collect 10 gems", "Menu": "Menu"} if self.prize else {"Menu": "Menu"},
        }[self.screen]

    def press(self, b):
        if b == "Start":
            self.screen, self.page = "Line", 0
        elif b == "Continue":
            if self.screen == "Line":
                self.page += 1
                self.screen = "Choice" if self.page >= 2 else "Line"
            elif self.screen == "Dark" and BUG == "stuck":
                pass
            else:
                self.screen, self.prize, self.chapter = "End", True, self.chapter + 1
                self.save(chapter=self.chapter)
        elif b in ("Open", "Stay"):
            self.screen = "Dark" if (b == "Stay") != (BUG == "branch") else "Door"
        elif b == "Collect":
            self.gems += 10
            self.taken = getattr(self, "taken", 0) + 1
            if BUG != "double" or self.taken > 1:
                self.prize, self.taken = False, 0
            self.save(gems=self.gems)
        elif b == "Menu":
            self.screen = "Menu"

    def faults(self):
        return (
            [
                {
                    "kind": "cut",
                    "object": "Canvas/Box/Choice",
                    "text": "Stay quiet",
                    "what": "lòi ra 40 px bên phải",
                    "rect": [0.7, 0.5, 0.4, 0.1],
                }
            ]
            if BUG == "cut" and self.screen == "Choice"
            else []
        )


class Runner(Game):
    """Three lanes and swipes, nothing to press while running. Coins are banked at the end of a run."""

    def __init__(self):
        super().__init__()
        self.bank, self.best, self.lane, self.dist, self.got = (
            self.kept.get("bank", 0),
            self.kept.get("best", 0),
            1,
            0,
            0,
        )

    def tick(self, dt):
        if self.screen == "Run":
            self.dist += dt * 12
            if int(self.dist / 20) > self.got / 3:
                self.got += 3
            if self.dist > 90:
                self.screen = "Crash"
                self.bank, self.best = self.bank + self.got, max(self.best, int(self.dist))
                self.save(bank=self.bank, **({} if BUG == "best" else {"best": self.best}))

    def away(self):
        if self.screen == "Run":
            self.screen = "Paused"

    def texts(self):
        if self.screen == "Run":
            return {
                "Run/Distance": f"{self.dist:.0f} m",
                "Run/Picked": f"x{self.got}",
                "Run/Lane": ["Left lane", "Middle lane", "Right lane"][self.lane]
                if 0 <= self.lane <= 2
                else "undefined",
            }
        return {
            "Home/Bank": f"Coins {self.bank}",
            "Home/Best": f"Best trophy: {self.best}",
            **({"End/Title": "Crashed!", "End/Got": f"+{self.got}"} if self.screen == "Crash" else {}),
        }

    def buttons(self):
        return {
            "Menu": {"Run": "RUN", "Garage": "Skins"},
            "Run": {},
            "Paused": {"Resume": "Resume"} if BUG != "stuck" else {},
            "Crash": {"Double": "x2 coins", "Home": "Home"} if self.got else {"Home": "Home"},
            "Garage": {"Skin": "Buy skin 6", "Close": "X"},
        }[self.screen]

    def swipe(self, dx, dy):
        if self.screen == "Run" and abs(dx) > abs(dy):
            self.lane = (
                self.lane + (1 if dx > 0 else -1)
                if BUG == "lane"
                else max(0, min(2, self.lane + (1 if dx > 0 else -1)))
            )

    def press(self, b):
        if b == "Run":
            self.screen, self.dist, self.got, self.lane = "Run", 0, 0, 1
        elif b == "Double":
            self.bank += self.got
            self.seen = getattr(self, "seen", 0) + 1
            if BUG != "double" or self.seen > 1:
                self.got, self.seen = 0, 0
            self.save(bank=self.bank)
        elif b == "Skin":
            if self.bank >= 6 or BUG == "debt":
                self.bank -= 6
                self.save(bank=self.bank)
        else:
            self.screen = {"Garage": "Garage", "Close": "Menu", "Home": "Menu", "Resume": "Run"}[b]


class Rpg(Game):
    """Town, bag, shop and a fight in turns."""

    def __init__(self):
        super().__init__()
        self.gold, self.potions, self.hp, self.foe, self.xp = (
            self.kept.get("gold", 40),
            self.kept.get("potions", 2),
            30,
            0,
            self.kept.get("xp", 0),
        )
        self.screen = "Town"

    def keep(self):
        self.save(gold=self.gold, potions=self.potions, xp=0 if BUG == "xp" else self.xp)

    def texts(self):
        t = {"Top/Gold": f"{self.gold} gold", "Top/XP": f"XP {self.xp}"}
        if self.screen == "Fight":
            t |= {
                "Fight/Hp": f"HP {self.hp}/30",
                "Fight/Foe": f"Slime {self.foe}",
                "Fight/Log": "Damage: -Infinity" if BUG == "inf" and self.foe < 6 else "Your turn",
            }
        if self.screen in ("Bag", "Shop"):
            t |= {
                "Bag/Stock": f"Potions in stock: {self.potions}",
                "Bag/Note": "%s restores 10 HP" % ("%s" if BUG == "format" else "Potion"),
            }
        return t

    def buttons(self):
        return {
            "Town": {"Hunt": "Hunt", "Bag": "Bag", "Shop": "Shop"},
            "Fight": {"Attack": "Attack", "Guard": "Guard"},
            "Loot": {"Take": "Take reward"},
            "Bag": {"Drink": "Drink", "Leave": "Back"},
            "Shop": {"Buy": "Buy potion 10", "Sell": "Sell potion 8", "Leave": "Back"},
        }[self.screen]

    def press(self, b):
        if b == "Hunt":
            self.screen, self.foe, self.hp = "Fight", 12, 30
        elif b == "Attack":
            self.foe -= 4
            self.hp -= 2
            if self.foe <= 0:
                self.screen, self.xp = "Loot", self.xp + 5
        elif b == "Guard":
            self.hp = max(1, self.hp - 1)
        elif b == "Take":
            self.gold += 15
            self.screen = "Town"
        elif b == "Buy" and self.gold >= 10:
            self.gold, self.potions = self.gold - 10, self.potions + 1
        elif b in ("Sell", "Drink") and (self.potions > 0 or BUG == "oversell"):
            self.potions -= 1
            self.gold += 8 if b == "Sell" else 0
            if b == "Drink" and BUG == "throw":
                self.fail("IndexOutOfRangeException: Index was outside the bounds of the array.")
        elif b == "Leave" and not (BUG == "trap" and self.screen == "Bag"):
            self.screen = "Town"
        elif b in ("Bag", "Shop"):
            self.screen = b
        self.keep()


class Cafe(Game):
    """Orders come in on a clock, energy pays for cooking, a tutorial hand at the start, two currencies in unnamed labels."""

    def __init__(self):
        super().__init__()
        self.cash, self.diamonds, self.energy, self.stars, self.t = (
            self.kept.get("cash", 0),
            self.kept.get("diamonds", 5),
            8,
            self.kept.get("stars", 0),
            0,
        )
        self.dish, self.order, self.seen, self.panel = "", "Tea", self.kept.get("seen", False), ""

    def tick(self, dt):
        self.t += dt
        if self.t > 6:
            self.t, self.energy = 0, min(8, self.energy + 1)

    def keep(self):
        self.save(
            cash=self.cash, diamonds=self.diamonds, seen=True, **({} if BUG == "stars" else {"stars": self.stars})
        )

    def away(self):
        if BUG == "call":
            self.energy = 0

    def texts(self):
        t = {
            "Canvas/Text (1)": f"Cash: {self.cash}",
            "Canvas/Text (2)": f"Diamonds: {self.diamonds}",
            "Canvas/Text (3)": f"Energy {self.energy}/8",
            "Canvas/Text (4)": f"{self.stars} stars",
        }
        if self.panel == "Level":
            t["Panel/Title"] = "Lorem ipsum dolor" if BUG == "lorem" else "New recipe!"
        return t | {"Order/Text": f"Guest wants {self.order}", "Order/Plate": self.dish or "Empty plate"}

    def buttons(self):
        if not self.seen:
            return {"Hand": "Tap here"}
        if self.panel == "Level":
            return {} if BUG == "panel" else {"Ok": "OK"}
        if self.panel == "Store":
            return {"Energy": "Fill energy 2", "Pack": "Free chest", "Exit": "X"}
        return {"MakeTea": "Tea", "MakeCake": "Cake", "Serve": "Serve", "Store": "Store"}

    def press(self, b):
        if b == "Hand":
            self.seen = True
        elif b in ("MakeTea", "MakeCake"):
            if self.energy > 0:
                self.energy, self.dish = self.energy - 1, b[4:]
            else:
                self.pop("No energy")
        elif b == "Serve":
            if self.dish == self.order or self.dish and BUG == "wrong":
                self.cash, self.stars, self.order = (
                    self.cash + 12,
                    self.stars + 1,
                    "Cake" if self.order == "Tea" else "Tea",
                )
                self.panel = "Level" if self.stars == 2 else ""
            self.dish = ""
        elif b == "Energy":
            if self.diamonds >= 2 or BUG == "gems":
                self.diamonds, self.energy = self.diamonds - 2, 8
        elif b == "Pack":
            now = time.monotonic()
            if now - getattr(self, "opened", 0) > 20 or BUG == "chest" and now - self.opened < 0.5:
                self.opened, self.cash = now, self.cash + 25
            else:
                self.pop("Come back later")
        else:
            self.panel = "Store" if b == "Store" else ""
        self.keep()


class Crashy(Game):
    """Dies on its only interesting button."""

    def texts(self):
        return {"Title": "Hello"}

    def buttons(self):
        return {"Map": "Map", "Help": "Help"}

    def press(self, b):
        if b == "Map":
            os._exit(139)


class World(Game):
    """A room one can stand in and look about, on a screen of any shape. Draws real pictures."""

    def __init__(self):
        super().__init__()
        self.pos, self.yaw, self.shape = (
            [0, 0, 0],
            0,
            int(arg("-screen-width", "1280")) / int(arg("-screen-height", "720")),
        )

    def texts(self):
        return {"Title": self.screen}

    def buttons(self):
        if self.screen == "Menu":
            return {"Enter": "Enter"}
        return {"Walk": "Walk", **({} if BUG == "narrow" and self.shape < 1.5 else {"Bag": "Bag"})}

    def press(self, b):
        if b == "Enter":
            self.screen = "Hall"
        elif b == "Walk":
            self.pos = [self.pos[0] + 5, 0, 0]

    def look(self, to):
        import math

        self.yaw = round(math.degrees(math.atan2(to[0] - self.pos[0], to[2] - self.pos[2]))) % 360

    def draw(self, file):
        from PIL import Image, ImageDraw

        im = Image.new("RGB", (320, round(320 / self.shape)), (90 + self.yaw % 50, 80, 70))
        ImageDraw.Draw(im).rectangle(
            [40, 40, 150, 90], fill=(200, 60, 190) if self.yaw == 90 else (40, 90, 60)
        )  # a pinkish poster is no fault
        if BUG == "pink" and self.yaw == (120 if hasattr(self, "ghost") else 45):
            ImageDraw.Draw(im).rectangle([200, 60, 260, 120], fill=(255, 0, 255))
        if BUG == "black" and self.screen == "Hall":
            im = Image.new("RGB", im.size)
        im.save(file)

    def world(self):
        thing = {
            "kind": "floating",
            "object": "Hall/Shelf/Box (3)",
            "what": "không chạm vào vật nào quanh nó, cách mặt dưới 0.80 m",
            "rect": [0.4, 0.4, 0.1, 0.1],
            "distance": 3.0,
            "sure": False,
        }
        return {
            "findings": [thing] if BUG == "float" and self.yaw == 180 else [],
            "seen": [{"name": "Shelf", "rect": [0, 0, 1, 1], "distance": 3}],
        }


class Depot(World):
    """The same, as the newer plugin sees it: it can be walked by itself, and a second camera goes through it on its own."""

    ghost = True

    def __init__(self):
        super().__init__()
        self.walked = 0

    def buttons(self):
        return {"Enter": "Enter"} if self.screen == "Menu" else {"Bag": "Bag"}

    def map(self):
        return [[x, 0, 1 if x < self.walked else 0] for x in range(10)]

    def spot(self, folder, n, of, at):
        files = []
        for k in range(6):
            self.yaw = 60 * k
            self.draw(folder / f"ghost-{n:03d}-{k}.jpg")
            files.append(f"ghost-{n:03d}-{k}.jpg")
        thing = {
            "kind": "floating",
            "object": "Hall/Shelf/Box (3)",
            "what": "không chạm vào vật nào quanh nó",
            "rect": [0.4, 0.4, 0.1, 0.1],
            "distance": 9.0 - n,
            "sure": False,
            "look": 2,
        }
        return {
            "n": n,
            "of": of,
            "at": at,
            "files": files,
            "seen": [["Shelf", "Box"]] * 6,
            **({"holds": [[[0.0, 0.0, 1.0, 1.0, 1.0]]] * 6} if BUG == "held" else {}),
            "findings": [thing] if BUG == "float" else [],
        }


class Sticks(World):
    """Walked with a stick on the screen that has to be held. Like many a phone game it tells nobody where its player stands."""

    ghost = True

    def __init__(self):
        super().__init__()
        self.steps = 0

    def buttons(self):
        return {"Enter": "Enter"} if self.screen == "Menu" else {"Bag": "Bag"}

    def texts(self):
        return {"Title": "Door reached" if self.steps >= 4 else self.screen}

    def steer(self, xy, to, ms):
        if self.screen == "Hall" and BUG != "deaf":
            if abs(xy[0] - 0.2) < 0.05 and to[1] < xy[1] and ms >= 1000:
                self.steps += 1
            elif abs(xy[0] - 0.7) < 0.05:
                self.yaw = (self.yaw + (90 if to[0] > xy[0] else -90)) % 360

    def draw(self, file):
        from PIL import Image, ImageDraw

        im, w = Image.new("RGB", (320, 180), (90 + self.yaw // 4, 80, 70)), 20 + 25 * self.steps
        ImageDraw.Draw(im).rectangle([160 - w, 90 - w, 160 + w, 90 + w], fill=(240, 230, 200))
        im.save(file)


class Guard(Game):
    """A guard catches you again and again; "Retry" is the only way on. No watched value tells which box is open."""

    def __init__(self):
        super().__init__()
        self.screen, self.box, self.caught = "Menu", "", 0

    def texts(self):
        return {"Title": "Past the guard" if self.screen == "Yard" else "Night"}

    def buttons(self):
        if self.box == "sure":
            return {"Cancel": "Cancel", "Leave": "Leave the game?"}
        if self.box == "caught":
            return {"Retry": "Retry", "ToMenu": "Main menu"}
        return (
            {"Enter": "Enter"} if self.screen == "Menu" else {"Go": "Go"} if self.screen == "Hall" else {"Bag": "Bag"}
        )

    def press(self, b):
        if b == "Enter":
            self.screen = "Hall"
        elif b == "Go":
            self.caught += 1
            self.box, self.screen = ("", "Yard") if self.caught > 5 else ("caught", "Hall")
        elif b in ("Retry", "ToMenu", "Cancel", "Leave"):
            self.box, self.screen = (
                {"Retry": "", "ToMenu": "sure", "Cancel": "caught", "Leave": ""}[b],
                "Menu" if b == "Leave" else self.screen,
            )


class Patrol(Depot):
    """A guard who sees you soon after you stand still in his light. While his box is open nobody can walk, though the list still offers it."""

    def __init__(self):
        super().__init__()
        self.lit, self.caught = 0.0, False

    def texts(self):
        return {
            "Title": "Past the guard"
            if self.walked >= 4
            else "Get out of the light"
            if self.screen == "Hall"
            else "Night"
        }

    def buttons(self):
        return (
            {"Enter": "Enter"}
            if self.screen == "Menu"
            else {"Retry": "Try again", "ToMenu": "Main menu"}
            if self.caught
            else {"Bag": "Bag"}
        )

    def tick(self, seconds):
        super().tick(seconds)
        self.lit += seconds if self.screen == "Hall" and not self.caught and not self.walked else 0
        if self.lit > 1.8:
            self.caught, self.lit = True, 0.0

    def press(self, b):
        if b == "Retry":
            self.caught = False
        elif b == "ToMenu":
            self.caught, self.screen = False, "Menu"
        else:
            super().press(b)


class Dial(World):
    """A lock whose dial is only drawn: no value tells that it turned, so whoever goes by values takes the button for dead."""

    ghost = True

    def __init__(self):
        super().__init__()
        self.turned = 0

    def buttons(self):
        return {"Enter": "Enter"} if self.screen == "Menu" else {"Turn": "Turn", "Try": "Try"}

    def texts(self):
        return {"Title": self.screen}

    def press(self, b):
        if b == "Turn" and BUG != "deaf":
            self.turned += 1
        elif b == "Try" and self.turned >= 5:
            self.screen = "Open"
        elif b == "Enter":
            self.screen = "Hall"

    def draw(self, file):
        from PIL import Image, ImageDraw

        im = Image.new("RGB", (320, 180), (60, 60, 70))
        ImageDraw.Draw(im).pieslice([110, 40, 210, 140], 45 * self.turned, 45 * self.turned + 60, fill=(240, 230, 200))
        im.save(file)


KINDS = {
    "patrol": Patrol,
    "dial": Dial,
    "guard": Guard,
    "sticks": Sticks,
    "depot": Depot,
    "crashy": Crashy,
    "cafe": Cafe,
    "idle": Idle,
    "puzzle": Puzzle,
    "shooter": Shooter,
    "story": Story,
    "runner": Runner,
    "rpg": Rpg,
    "world": World,
}
# What each planted fault is, the words that must be in the finding, and whether it takes an AI: to know that it is wrong, or to win a level first.
PLANTED = {
    ("idle", "nan"): ("Coins", False),
    ("idle", "negative"): ("Coins", False),
    ("idle", "lost"): ("Coins", False),
    ("idle", "double"): ("DailyGift", False),
    ("idle", "raw"): ("{0}", False),
    ("idle", "price"): ("Coins", True),
    ("puzzle", "stuck"): ("kẹt", False),
    ("puzzle", "negative"): ("Moves", False),
    ("puzzle", "lost"): ("Level", True),
    ("puzzle", "crash"): ("tự thoát", True),
    ("puzzle", "nolevel"): ("", True),
    ("shooter", "interrupt"): ("Lives", False),
    ("shooter", "negative"): ("Bullets", False),
    ("shooter", "exception"): ("NullReference", False),
    ("shooter", "key"): ("TAP_TO_START_HINT", False),
    ("shooter", "score"): ("", True),
    ("story", "null"): ("null", False),
    ("story", "stuck"): ("kẹt", False),
    ("story", "double"): ("Collect", False),
    ("story", "cut"): ("Choice", False),
    ("story", "branch"): ("", True),
    ("runner", "best"): ("Best", False),
    ("runner", "lane"): ("undefined", False),
    ("runner", "stuck"): ("kẹt", False),
    ("runner", "double"): ("Double", False),
    ("runner", "debt"): ("Coins", False),
    ("cafe", "stars"): ("Text (4)", False),
    ("cafe", "call"): ("Text (3)", False),
    ("cafe", "lorem"): ("Lorem", False),
    ("cafe", "panel"): ("kẹt", False),
    ("cafe", "gems"): ("Text (2)", False),
    ("cafe", "chest"): ("Pack", False),
    ("cafe", "wrong"): ("", True),
    ("rpg", "xp"): ("XP", False),
    ("rpg", "inf"): ("Infinity", False),
    ("rpg", "format"): ("%s", False),
    ("rpg", "oversell"): ("Stock", False),
    ("rpg", "throw"): ("IndexOutOfRange", False),
    ("rpg", "trap"): ("kẹt", False),
}


async def main():
    game, seq, rev, frame, session, last, done = KINDS[arg("--kind")](), 0, 1, 0, None, "", {}
    hands, scans, frozen, spots, folder = "owl", 0, False, {}, Path(arg("--reproowl-evidence", "."))
    async with websockets.connect(arg("--reproowl-url")) as ws:
        lock = asyncio.Lock()

        async def send(kind, **body):
            nonlocal seq
            async with lock:
                seq += 1
                await ws.send(
                    json.dumps(
                        {
                            "v": 1,
                            "run": arg("--reproowl-run"),
                            "seq": seq,
                            "type": kind,
                            **({"session": session} if session else {}),
                            **body,
                        },
                        ensure_ascii=False,
                    )
                )

        def facts():
            return {"text." + k: v for k, v in game.texts().items()} | (
                {"text.Float": game.float} if time.monotonic() < game.until else {}
            )

        async def state(always=False):
            nonlocal rev, last
            ui, objects = [], []
            spots.clear()
            for k, (name, text) in enumerate(game.buttons().items()):
                xy = [0.15 + 0.2 * (k % 4), 0.85]
                spots[name] = xy
                ui.append(
                    {"id": name, "text": text, "xy": xy, "size": [0.16, 0.08], "interactable": True, "covered": False}
                )
            for k, name in enumerate(game.pieces()):
                xy = [0.2 + 0.2 * (int(name[4:]) % 3), 0.3 + 0.15 * (int(name[4:]) // 3)]
                spots[name] = xy
                objects.append(
                    {
                        "id": name,
                        "xy": xy,
                        "in_view": True,
                        "reachable": True,
                        "interactable": True,
                        "action": "tap",
                        "distance": 1,
                        "prompt": "",
                        "title": f"colour {game.board[int(name[4:])]}",
                    }
                )
            if isinstance(game, Sticks) and game.screen == "Hall":
                objects += [
                    {
                        "id": name,
                        "xy": [x, 0.6],
                        "in_view": True,
                        "reachable": True,
                        "interactable": True,
                        "action": "tap+drag",
                        "distance": 1,
                        "prompt": "",
                        "title": "",
                    }
                    for name, x in (("Move stick", 0.2), ("Look surface", 0.7))
                ]
            now = {
                "scene": game.screen if game.screen == "Menu" else "Game",
                "facts": facts(),
                "ui": ui,
                "objects": objects,
                "player": None
                if isinstance(game, (Sticks, Dial)) or getattr(game, "ghost", False) and game.screen == "Menu"
                else {"pos": game.pos, "yaw": game.yaw, "pitch": 0}
                if isinstance(game, World)
                else {"pos": [0, 0, 0]},
            }
            if always or json.dumps(now) != last:
                rev += json.dumps(now) != last
                last = json.dumps(now)
                await send("state", state_rev=rev, frame_id=frame, mono_ms=int(time.monotonic() * 1000), state=now)
            for text in game.logs:
                await send("log", level="exception", message=text, stack="Menu.Open () (at Assets/Menu.cs:41)")
            game.logs.clear()

        async def run():
            nonlocal frame
            then = time.monotonic()
            while True:
                await asyncio.sleep(0.1)
                now = time.monotonic()
                if not frozen:
                    frame += 1
                    game.tick(now - then)
                    if session:
                        await state()
                then = now

        def press(xy):
            name = min(spots, key=lambda s: abs(spots[s][0] - xy[0]) + abs(spots[s][1] - xy[1]), default=None)
            if (
                name is None
                or abs(spots[name][0] - xy[0]) + abs(spots[name][1] - xy[1]) > 0.06
                or name not in {*game.buttons(), *game.pieces()}
            ):
                return None
            game.press(name)
            return name

        async def person():
            """Somebody at the controls: presses the buttons named after --person, and the witness reports each press."""
            for name in arg("--person").split(","):
                await asyncio.sleep(1)
                if name in spots:
                    xy = spots[name]
                    await send("event", name="press", data={"xy": xy, "hit": name})
                    await asyncio.sleep(0.05)
                    press(xy)
                    await send("event", name="release", data={"xy": xy, "ms": 60})
                    await state()

        async def flicker():
            while True:
                await asyncio.sleep(3)
                if session:
                    files = [f"suspect-01-{n}.png" for n in ("before", "odd", "after")]
                    [game.draw(folder / f) for f in files]
                    await send(
                        "event",
                        name="frame_suspect",
                        data={
                            "name": "suspect-01",
                            "frame_id": frame,
                            "frames": 1,
                            "changed": 0.4,
                            "same": 0.0,
                            "files": files,
                        },
                    )

        await send(
            "hello",
            token=arg("--reproowl-token") or os.environ["REPROOWL_TOKEN"],
            project=arg("--reproowl-project"),
            build=arg("--reproowl-build"),
            unity="none",
            platform="arcade",
            capabilities=[
                *(["motion"] if hasattr(game, "draw") else []),
                "observe",
                "input",
                "reset",
                "audit",
                "freeze",
                "double",
                "interrupt",
                "hands",
                *(["capture", "world"] if isinstance(game, World) else []),
                *(["ghost"] if getattr(game, "ghost", False) and not isinstance(game, (Sticks, Dial)) else []),
            ],
            viewport=[1280, 720] if isinstance(game, World) else [1080, 1920],
        )

        async def limp():
            """A guard whose pose jumps, and the frames around it a moment later."""
            while True:
                await asyncio.sleep(2)
                if session and game.screen == "Hall":
                    name = f"strip-{frame}-motion"
                    await send(
                        "event",
                        name="motion",
                        data={
                            "kind": "jump",
                            "object": "Hall/Guard(Clone)",
                            "much": 71.0,
                            "distance": 3.0,
                            "rect": [0.4, 0.2, 0.1, 0.5],
                            "strip": name,
                            "frame_id": frame,
                        },
                    )
                    await asyncio.sleep(0.2)
                    shots = [
                        {"file": f"{name}-{frame + k}.jpg", "frame": frame + k, "ms": k * 16} for k in range(-3, 3)
                    ]
                    [game.draw(folder / x["file"]) for x in shots]
                    await send("event", name="strip", data={"name": name, "frame_id": frame, "frames": shots})

        async def film():
            """What the plugin's camera leaves for whoever watches."""
            while True:
                game.draw(folder / "live.tmp.jpg")
                os.replace(folder / "live.tmp.jpg", folder / "live.jpg")
                await asyncio.sleep(0.4)

        clock = asyncio.create_task(run())
        guard = asyncio.create_task(limp()) if BUG == "limp" else None  # noqa: F841
        reel = (  # noqa: F841
            asyncio.create_task(film())
            if hasattr(game, "draw") and ("RECHECK" in folder.name or isinstance(game, (Sticks, Dial)))
            else None
        )  # noqa: F841
        flash = asyncio.create_task(flicker()) if BUG == "flash" and "--reproowl-frame-watch" in sys.argv else None  # noqa: F841
        async for raw in ws:
            m = json.loads(raw)
            session = m["session"]
            if m["type"] in ("ready", "observe"):
                await state(True)
            elif m["type"] == "heartbeat":
                await send("heartbeat", mono_ms=int(time.monotonic() * 1000))
            elif m["type"] == "stop":
                clock.cancel()
                return
            elif m["type"] == "act":
                if m["id"] not in done:
                    hit, data, op = None, {}, m["op"]
                    if hands == "person" and op in ("tap", "double", "hold", "drag", "key"):
                        await send("ack", id=m["id"], accepted=False, reason="person_plays", state_rev=rev)
                        continue
                    if op not in ("freeze", "audit", "capture"):
                        frozen = False
                    scans += op == "scan"
                    if op == "roam" and BUG == "moved" and scans < 2:
                        await send("ack", id=m["id"], accepted=False, reason="no_map", state_rev=rev)
                        continue
                    if op == "roam" and getattr(game, "caught", 0) is True:
                        await send("ack", id=m["id"], accepted=False, reason="cannot_steer", state_rev=rev)
                        continue
                    if op in ("tap", "hold"):
                        hit = press(m["xy"])
                    elif op == "drag" and isinstance(game, Sticks):
                        for _ in range(
                            0, m.get("ms", 0), 250
                        ):  # it goes on beating while the stick is held, as the plugin does
                            await asyncio.sleep(0.25)
                            await send("heartbeat")
                        game.steer(m["xy"], m["to"], m.get("ms", 0))
                    elif op == "drag" and hasattr(game, "swipe"):
                        game.swipe(m["to"][0] - m["xy"][0], m["to"][1] - m["xy"][1])
                    elif op == "double":
                        hit = press(m["xy"])
                        data = {"between": facts()}
                        press(m["xy"])
                    elif op == "interrupt":
                        game.away()
                        await asyncio.sleep(min(1, m.get("ms", 1000) / 1000))
                    elif op == "freeze":
                        frozen = m["on"]
                    elif op == "hands":
                        hands = m["who"]
                        if hands == "person" and "--person" in sys.argv:
                            asyncio.create_task(person())
                    elif op == "look_at":
                        game.look(m["point"])
                    elif op == "capture":
                        game.draw(folder / (m["name"] + ".png"))
                    elif op == "world":
                        data = game.world()
                    elif op == "learn":
                        data = {
                            "walk": "none" if BUG == "stiff" else "keys",
                            "look": "right",
                            "degrees": 0.13,
                            "speed": 2,
                        }
                        if BUG == "own":
                            await send(
                                "log",
                                level="exception",
                                message="IndexOutOfRangeException: outside",
                                stack="ReproOwl.OwlCapture.Gray (System.Byte[] rgba)",
                                frame_id=frame,
                                mono_ms=0,
                            )
                    elif op == "scan":
                        only, of = m.get("point"), 1 if m.get("point") else min(4, m.get("spots", 0))
                        data = {"cells": 10, "spots": of, "left_out": 0, "map": game.map()}

                        async def fly():
                            for n in range(1, of + 1):
                                await asyncio.sleep(0.2)
                                await send(
                                    "event", name="spot", data=game.spot(folder, n, of, only or [n * 3.0, 1.6, 0.0])
                                )
                            await send("event", name="scanned", data={"done": of, "of": of})

                        asyncio.create_task(fly())
                    elif op == "roam":
                        await asyncio.sleep(0.3)
                        game.walked = min(10, game.walked + 4)
                        game.pos = [game.walked, 0, 0]
                        data = {"cells": 10, "walked": game.walked, "behind_doors": 0, "stuck": 0, "map": game.map()}
                        if BUG == "fell":
                            await send("event", name="fell", data={"at": [3.0, -40.0, 0.0], "floor": 0.0})
                    elif op == "audit":
                        data = {
                            "viewport": [1080, 1920],
                            "safe": [0, 0, 1, 1],
                            "findings": game.faults(),
                            "places": {f"Canvas/{k}": [v[0] - 0.08, v[1] - 0.04, 0.16, 0.08] for k, v in spots.items()},
                        }
                    await state()
                    done[m["id"]] = {
                        "id": m["id"],
                        "status": "no_effect" if op == "learn" and BUG == "stiff" else "handled",
                        **({"note": "all_walked"} if op == "roam" and game.walked >= 10 else {}),
                        "hit": f"file:{m['name']}.png" if op == "capture" else hit and f"ui:{hit}",
                        "data": data,
                        "frame_id": frame,
                        "mono_ms": int(time.monotonic() * 1000),
                        "state_rev": rev,
                    }
                await send("ack", id=m["id"], accepted=True, state_rev=rev)
                await send("result", **done[m["id"]])


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except websockets.ConnectionClosed:
        pass
