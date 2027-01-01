"""Finished builds on a phone: the file itself, the pictures, the library, and a whole test with a pretended phone and a pretended AI."""

import asyncio
import json
import plistlib
import struct
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from reproowl.brain import library, touchmind
from reproowl.brain.mind import Mind as Mind_
from reproowl.core.profile import BadProfile
from reproowl.play import film, sight, touch
from reproowl.targets import bundle, device, emulator


def metadata(texts, names):
    data = b"".join(t.encode() for t in texts)
    table, at = b"", 0
    for t in texts:
        table += struct.pack("<ii", len(t.encode()), at)
        at += len(t.encode())
    strings = b"\0".join(n.encode() for n in names) + b"\0"
    lo = 8 + 48
    head = [lo, len(table), lo + len(table), len(data), lo + len(table) + len(data), len(strings)] + [0] * 6
    return struct.pack("<Ii", 0xFAB11BAF, 31) + struct.pack("<12i", *head) + table + data + strings


def test_words_of_a_build():
    said = bundle.words(
        metadata(
            ["TAP TO START", "BEST SCORE", "{0:D2}:{1}", "Not enough coins!"],
            [
                "mscorlib.dll",
                "StringBuilder",
                "Assembly-CSharp.dll",
                "PlayerController",
                "ShopManager",
                "UnityEngine.dll",
                "Transform",
            ],
        )
    )
    assert (
        "TAP TO START" in said["said"]
        and "Not enough coins!" in said["said"]
        and not any("{0" in t for t in said["said"])
    )
    assert set(said["names"]) == {"PlayerController", "ShopManager"}
    assert bundle.words(b"nothing of the kind" * 9) == {"said": [], "names": []}


def thin(encrypted=0):
    """The head of an iPhone program: one arm64 slice with the command that says whether Apple locked it."""
    lock = struct.pack("<6I", 0x2C, 24, 0x4000, 0x4000, encrypted, 0)
    return struct.pack("<8I", 0xFEEDFACF, 0x100000C, 0, 2, 1, len(lock), 0, 0) + lock + b"\0" * 64


def ipa(folder, locked=0, **info):
    file = folder / "Game.ipa"
    with zipfile.ZipFile(file, "w") as z:
        z.writestr(
            "Payload/Game.app/Info.plist",
            plistlib.dumps(
                {
                    "CFBundleExecutable": "Game",
                    "CFBundleIdentifier": "com.test.game",
                    "CFBundleDisplayName": "Trò Chơi",
                    "CFBundleShortVersionString": "1.2",
                    "UIDeviceFamily": [1, 2],
                    "UISupportedInterfaceOrientations": ["UIInterfaceOrientationLandscapeLeft"],
                    **info,
                }
            ),
        )
        z.writestr("Payload/Game.app/Game", thin(locked))
        z.writestr(
            "Payload/Game.app/Data/globalgamemanagers",
            b"6000.3.27f1\0Assets/Scenes/Menu.unity\0Assets/Scenes/Play.unity",
        )
        z.writestr(
            "Payload/Game.app/Data/" + bundle.METADATA,
            metadata(["TAP TO START"], ["Assembly-CSharp.dll", "LevelManager"]),
        )
    return file


def test_an_ipa_tells_what_it_is(tmp_path):
    b = bundle.read(str(ipa(tmp_path)))
    assert (b["platform"], b["id"], b["name"], b["version"], b["landscape"]) == (
        "ios",
        "com.test.game",
        "Trò Chơi",
        "1.2",
        True,
    )
    assert (
        b["engine"] == "Unity 6000.3.27f1"
        and b["scenes"] == ["Menu", "Play"]
        and b["words"] == ["TAP TO START"]
        and b["names"] == ["LevelManager"]
        and b["problems"] == []
    )


def test_archives_of_xcode_are_offered_newest_first(tmp_path, monkeypatch):
    import os

    monkeypatch.setattr(bundle.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(bundle.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", ""))
    for n, (app, version) in enumerate((("One", "1"), ("One", "2"), ("Two", "7"))):
        a = tmp_path / f"Library/Developer/Xcode/Archives/2026-12-0{n + 1}/{app} {version}.xcarchive"
        with zipfile.ZipFile(
            ipa(
                tmp_path, CFBundleIdentifier=f"com.t.{app}", CFBundleDisplayName=app, CFBundleShortVersionString=version
            )
        ) as z:
            z.extractall(tmp_path / f"x{n}")
        (a / "Products").mkdir(parents=True)
        (tmp_path / f"x{n}/Payload").rename(a / "Products/Applications")
        os.utime(a, (1000 + n, 1000 + n))
    near = bundle.nearby()
    assert [(b["name"], b["version"]) for b in near] == [("Two", "7 ()"), ("One", "2 ()")]
    assert bundle.read(near[0]["path"])["id"] == "com.t.Two"


def test_faults_in_an_ipa(tmp_path):
    b = bundle.read(
        str(
            ipa(
                tmp_path,
                UIDeviceFamily=[1],
                NSCameraUsageDescription="camera",
                NSAppTransportSecurity={"NSAllowsArbitraryLoads": True},
            )
        )
    )
    assert {q["check"] for q in b["problems"]} == {"ipad", "permission", "http"}


def test_a_copy_from_the_store_is_refused(tmp_path):
    with pytest.raises(BadProfile, match="App Store"):
        bundle.read(str(ipa(tmp_path, locked=1)))
    with pytest.raises(BadProfile, match="đường dẫn"):
        bundle.read(str(tmp_path / "none.txt"))


@pytest.mark.skipif(not bundle._tool("aapt2"), reason="no Android tools on this machine")
def test_faults_in_an_apk(tmp_path):
    jar = max(Path(bundle._tool("aapt2")).parents[2].glob("platforms/*/android.jar"), default=None)
    if not jar:
        pytest.skip("no Android platform")
    (tmp_path / "AndroidManifest.xml").write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.test.game"><uses-sdk android:minSdkVersion="24" android:targetSdkVersion="33"/><uses-permission android:name="android.permission.CAMERA"/>'
        '<application android:label="Game" android:debuggable="true"><activity android:name=".Main" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>'
    )
    file = tmp_path / "game.apk"
    subprocess.run(
        [bundle._tool("aapt2"), "link", "-o", file, "-I", jar, "--manifest", tmp_path / "AndroidManifest.xml"],
        check=True,
        capture_output=True,
    )
    elf = b"\x7fELF\x02\x01\x01" + b"\0" * 25 + struct.pack("<QQIHHH", 64, 0, 0, 64, 56, 1) + b"\0" * 6
    part = struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, 100, 100, 4096)
    with zipfile.ZipFile(file, "a") as z:
        z.writestr("lib/arm64-v8a/libunity.so", elf + part)
    b = bundle.read(str(file))
    assert (
        (b["platform"], b["id"], b["name"], b["target"]) == ("android", "com.test.game", "Game", "33")
        and b["activity"] == "com.test.game.Main"
        and b["engine"].startswith("Unity")
    )
    assert {q["check"] for q in b["problems"]} >= {"debuggable", "target", "page"}


# ---------------------------------------------------------------- film and library


def scene(file, x, white=False):
    im = Image.new("RGB", (480, 270), (40, 70, 60))
    ImageDraw.Draw(im).rectangle((x, 100, x + 40, 160), fill=(220, 180, 40))
    if white:
        ImageDraw.Draw(im).rectangle((100, 0, 400, 200), fill=(255, 255, 255))
    im.save(file)
    return file


def test_a_flash_is_seen_and_movement_is_not(tmp_path):
    shots = [(i * 16, scene(tmp_path / f"{i:02}.png", i * 6, white=i in (12, 13))) for i in range(30)]
    cells = [(at, film.small(f)) for at, f in shots]
    assert film.flashes(cells) == [12]
    assert film.flashes([c for i, c in enumerate(cells) if i not in (12, 13)]) == []
    cut = [
        (i * 16, film.small(scene(tmp_path / "c.png", 60, white=i >= 10))) for i in range(20)
    ]  # a new screen that stays
    assert film.flashes(cut) == []
    assert Image.open(film.strip(shots, tmp_path / "s.jpg")).width == 1260 and film.moving(shots, tmp_path / "m.gif")


@pytest.mark.parametrize("lies", [0, 90, 180, -90])
def test_a_film_is_laid_the_way_the_screen_is(tmp_path, lies):
    phone = device.Handset({"id": "x"}, tmp_path)
    phone.last, phone.wide = scene(tmp_path / "now.png", 60, white=True), True
    with Image.open(phone.last) as im:
        im.rotate(-lies, expand=True).save(tmp_path / "f.png")
    assert phone._lie([tmp_path / "f.png"]) == lies
    device._turn([tmp_path / "f.png"], lies)
    assert Image.open(tmp_path / "f.png").size == (480, 270)


def test_white_between_two_screens(tmp_path):
    a, b, white = (film.small(scene(tmp_path / f"{n}.png", x)) for n, x in (("a", 20), ("b", 380), ("w", 0)))
    white = bytes([255]) * len(a)
    fade = [bytes(min(255, v + d) for v in a) for d in (60, 120, 180)]
    at = lambda cells: [(i * 16, c) for i, c in enumerate(cells)]
    assert film.flashes(at([a] * 5 + [white] * 2 + [b] * 5)) == [5]
    assert film.flashes(at([a] * 5 + fade + [white] * 2 + fade[::-1] + [b] * 5)) == []  # a fade is meant
    assert film.flashes(at([a] * 5 + [white] * 30 + [b] * 5)) == []  # a white page
    other = film.small(scene(tmp_path / "o.png", 20, white=True))
    assert film.flashes(at([a] * 5 + [bytes(len(a))] * 2 + [other] * 5)) == []


def test_one_changed_word_is_a_change(tmp_path):
    def page(word):
        im = Image.new("RGB", (1206, 2622), (40, 120, 90))
        ImageDraw.Draw(im).text((200, 500), word, fill=(255, 255, 255), font_size=66)
        im.save(tmp_path / f"{word}.jpg", quality=88)
        return tmp_path / f"{word}.jpg"

    assert film.changed(page("Coins: 20"), page("Coins: 35")) > 0.0001
    assert film.changed(page("Coins: 20"), page("Coins: 20")) == 0


def test_a_stall_counts_only_in_movement(tmp_path):
    frames = [film.small(scene(tmp_path / "a.png", i * 12)) for i in range(20)]
    times = [i * 16 + (600 if i > 10 else 0) for i in range(20)]
    assert film.stalls(list(zip(times, frames)), 250) == [(160, 616)]
    assert film.stalls([(t, frames[0]) for t in times], 250) == []


def test_contrast_is_a_number(tmp_path):
    def words(ink, paper):
        im = Image.new("RGB", (400, 100), paper)
        ImageDraw.Draw(im).text((20, 10), "NEW BEST", fill=ink, font_size=60)
        im.save(tmp_path / "w.png")
        return sight.contrast(tmp_path / "w.png", [0, 0, 1, 1])

    assert (
        words((255, 255, 255), (0, 0, 0)) > 20
        and words((120, 250, 90), (5, 120, 160)) > 3
        and words((90, 110, 120), (80, 100, 110)) < 1.4
    )


async def test_chinese_does_not_reach_the_reader():
    m = Mind_.__new__(Mind_)
    asked = []

    async def once(task, system, user, *a):
        asked.append(user)
        return {"what": "nhân vật bị ghi碰撞 lại", "n": 3}

    m._ask = once
    assert await m.ask("judge", "", "Màn chơi", {}) == {"what": "nhân vật bị ghi lại", "n": 3} and len(asked) == 2
    assert (await m.ask("judge", "", "游戏", {}))["what"] == "nhân vật bị ghi碰撞 lại" and len(asked) == 3


def test_the_library_finds_what_fits():
    s = library.Shelf(
        library.cards(
            "# Luật của game\nNgười chơi mất một mạng khi chạm vào ống nước, và hồi lại sau ba mươi phút chờ.", "own"
        )
    )
    assert "Luật" in s.find("chạm ống nước mất mạng")[0]["title"]
    assert s.find("rhythm tapping bird pipes") and not s.find("the of and")
    assert all(c["book"] == "looking" for c in s.find("text cut off by the notch", books=("looking",)))
    assert len(library.read(s.find("rhythm tapping bird pipes", 5))) < 1700


# ---------------------------------------------------------------- a whole test


class Phone(device.Handset):
    """A little game on a pretended phone: a menu with START and STORE, a round, coins."""

    deep = False
    platform = "ios"

    def __init__(self, about, folder, shape=""):
        super().__init__(about, folder)
        self.name, self.points, self.wide, self.pixels, self.app_log, self.up = (
            "Máy giả",
            (400, 800),
            False,
            (400, 800),
            "",
            False,
        )
        self.bugs, self.screen, self.touches = Phone.bugs, "menu", Phone.touches

    async def open(self, say=lambda t: None): ...
    async def install(self, app):
        Phone.coins = 30

    async def look_how_held(self): ...
    async def start(self):
        self.screen, self.up = "menu", True

    async def stop(self):
        self.up = False
        if "forgets" in self.bugs:
            Phone.coins = 0

    async def alive(self):
        return self.up

    async def home(self): ...
    async def back_to_game(self): ...
    async def alert(self):
        return None

    async def use(self):
        return {"memory": 200}

    async def close(self, rest=True): ...
    def log(self):
        return self.app_log

    def crash(self, since):
        return "EXC_BAD_ACCESS\n0 Game Shop.Open 0x12f0" if not self.up else ""

    async def film(self, to):
        self.reel = to

    async def cut(self):
        return self.reel

    async def frames(self, video, into, longest, every):
        into.mkdir(exist_ok=True)
        return [(i * 16, scene(into / f"{i}.png", i * 5, white="flash" in self.bugs and i == 9)) for i in range(20)]

    async def shot(self, to):
        im = Image.new("RGB", (400, 800), (30, 90, 80) if self.screen == "menu" else (120, 60, 40))
        d = ImageDraw.Draw(im)
        for i in range(0, 400, 20):
            d.line((i, 0, i + 90, 800), fill=(i // 2, 120, 90))
        d.text((20, 20), f"{self.screen} {Phone.coins}", fill=(255, 255, 255))
        im.save(to, "JPEG")
        return to

    async def touch(self, fingers):
        for f in fingers:
            self.touches.append(f)
            y = f[0]["y"]
            if self.screen == "menu" and y < 0.5:
                self.screen = "play"
            elif self.screen == "menu":
                if "crash" in self.bugs:
                    self.up = False
                if "error" in self.bugs:
                    self.app_log += "NullReferenceException: Object reference not set\n  at Shop.Open () [0x00012]\n"
            else:
                Phone.coins += 1


class Provider:
    name, sharp = "giả", True


class Mind:
    provider, run = Provider(), 1

    def __init__(self):
        self.k = None

    def known(self, project):
        return self.k

    async def weigh(self, *a):
        return {"answer": "held", "because": "đúng", "title": "", "observed": ""}

    async def sum_up(self, *a):
        return {"headline": "Xong", "fine": [], "worry": [], "untested": []}

    async def twin(self, new, old):
        return next((i for i, o in enumerate(old) if "hai lần" in new and "2 lần" in o), -1)

    async def still_there(self, *a):
        return {"answer": "yes", "because": "vẫn thấy"}


@pytest.fixture
def play(tmp_path, monkeypatch):

    async def identify(*a):
        return {
            "about": "A toy",
            "loop": "Tap",
            "controls": ["tap"],
            "features": ["store"],
            "real_time": True,
            "three_d": Phone.deep,
            "kind": "casual",
            "also": "casual",
        }

    async def missions(*a, **k):
        return [{"goal": "open everything", "right": "it opens", "title": "Mở hết", "why": "để thử", "card": ""}]

    async def nothing(*a, **k):
        return []

    async def turn(*a, **k):
        what, y, act = next(Phone.moves, ("", 0, "done"))
        return {
            "screen": "Menu" if what != "play" else "Play",
            "now": "coins 30",
            "why": "thử",
            "act": act if act not in ("done", "stuck") else "wait",
            "what": what,
            "at": [500, y],
            "to": [500, y],
            "seconds": 1,
            "every": 0.3,
            "look_up": "",
            "odd": Phone.odd if act == "done" else "",
            "done": act == "done",
            "stuck": act == "stuck",
        }

    async def find(mind, what, picture):
        return [0.5, {"START": 0.2, "STORE": 0.8}.get(what, 0.5)]

    async def kept(mind, p, shelf, what, before, after):
        return {
            "answer": "broken" if Phone.coins == 0 else "held",
            "observed": "xu còn 0" if Phone.coins == 0 else "còn đủ",
            "before": "",
            "after": "",
        }

    async def honest(*a):
        return {
            "real": True,
            "title": "Tiền bị trừ hai lần",
            "observed": "mất 20 xu",
            "kind": "logic",
            "severity": "P1",
            "rule": "",
        }

    async def same(*a):
        return False

    async def apart(*a):
        return False

    for name, f in {
        "identify": identify,
        "missions": missions,
        "faults": nothing,
        "controls": nothing,
        "turn": turn,
        "find": find,
        "kept": kept,
        "honest": honest,
        "same_problem": same,
        "behind": apart,
    }.items():
        monkeypatch.setattr(touchmind, name, f)
    monkeypatch.setattr(device, "get", lambda about, folder, shape="": Phone(about, folder, shape))
    real = asyncio.sleep
    monkeypatch.setattr(touch.asyncio, "sleep", lambda s: real(min(s, 0.001)))

    def make(bugs=(), way=(), odd="", body=None):
        Phone.bugs, Phone.touches, Phone.moves, Phone.odd = set(bugs), [], iter(way), odd
        app = tmp_path / "b/Game.app"
        app.mkdir(parents=True, exist_ok=True)
        (app.parent / "about.json").write_text(
            json.dumps(
                {
                    "platform": "ios",
                    "name": "Game",
                    "id": "com.t",
                    "words": [],
                    "names": [],
                    "scenes": [],
                    "problems": [],
                    "engine": "Unity",
                }
            )
        )
        from types import SimpleNamespace as N

        from reproowl.core.store import Store

        folder = tmp_path / f"run{len(list(tmp_path.glob('run*')))}"
        case = N(id="AI-TEST-1", title="t", steps=[body or {"auto": {"seconds": 60}}])
        return touch.TouchPlay(
            N(id="toy", data={}),
            case,
            {"id": "b1", "command": ["phone", str(app)]},
            folder,
            "",
            "",
            {},
            mind=Mind(),
            store=Store(tmp_path / f"{folder.name}.db"),
        )

    return make


WAY = [("START", 200, "tap"), ("play", 500, "beat")]


async def test_a_sound_game_gives_no_problem(play):
    p = play(way=WAY)
    out = await p.run()
    assert out.findings == [] and not out.reason and out.verdict == "PASS", (out.reason, out.findings)
    assert out.data["missions"][0]["verdict"] == "held" and [m["title"] for m in out.data["missions"][1:]] == [
        "Bấm Home rồi quay lại",
        "Tắt hẳn rồi mở lại",
    ]
    assert len(Phone.touches) >= 4 and out.data["phone"]["simulated"] and out.data["summary"]["headline"] == "Xong"


@pytest.mark.parametrize(
    "bug,check,kind",
    [
        ("crash", "crash", "error"),
        ("error", "error", "error"),
        ("flash", "flash", "look"),
        ("forgets", "kept", "logic"),
    ],
)
async def test_a_planted_fault_is_found_and_happens_again(play, bug, check, kind):
    way = [("STORE", 800, "tap")]
    found = [f for f in (await play([bug], way).run()).findings if f["recipe"]["check"] == check]
    assert found and found[0]["kind"] == kind, bug
    recipe = json.loads(json.dumps(found[0]["recipe"]))
    again = play([bug], body={"again": {"recipe": recipe}})
    await again.run()
    assert again.again["still"] is True, again.again
    if check != "claim":  # what the eye decides is pretended here
        healed = play([], body={"again": {"recipe": recipe}})
        await healed.run()
        assert healed.again["still"] is False


async def test_a_hopeless_mission_is_given_up(play):
    p = play(
        way=[
            ("STORE", 800, "tap"),
            ("STORE", 800, "tap"),
            ("STORE", 800, "tap"),
            ("", 0, "stuck"),
            ("STORE", 800, "tap"),
        ]
    )
    out = await p.run()
    assert out.data["missions"][0]["verdict"] == "missed" and out.data["missions"][0]["moves"] == 4
    assert any("GIVEN UP" in h for h in p.history)


async def test_faults_of_the_file_are_told_without_a_phone(play, monkeypatch):
    p = play()
    p.about["problems"] = [bundle.problem("debuggable", "Bản build đang bật debug", "có cờ debuggable", "P1", "Tắt")]

    async def none(self, say=None):
        raise device.DeviceGone("Chưa có điện thoại")

    monkeypatch.setattr(Phone, "open", none)
    out = await p.run()
    assert [f["title"] for f in out.findings] == ["Bản build đang bật debug"] and out.reason == "Chưa có điện thoại"
    recipe = out.findings[0]["recipe"]
    for problems, still in ((p.about["problems"], True), ([], False)):
        again = play(body={"again": {"recipe": recipe}})
        again.about["problems"] = problems
        await again.run()
        assert again.again["still"] is still


def test_the_direct_way_leaves_out_detours():
    way = [
        {"tap": {"ui": "PLAY"}, "on": "menu"},
        {"pause": 1},
        {"tap": {"ui": "MENU"}, "on": "play"},
        {"tap": {"ui": "SHOP"}, "on": "menu"},
        {"tap": {"ui": "BUY"}, "on": "shop"},
        {"tap": {"ui": "BUY"}, "on": "shop"},
    ]
    assert [s["tap"]["ui"] for s in touch.direct(way)] == ["SHOP", "BUY"]
    assert touch.direct([{"tap": {"ui": "A"}}, {"tap": {"ui": "A"}}]) == [{"tap": {"ui": "A"}}] * 2


async def test_what_strikes_the_player_is_weighed(play):
    out = await play(way=WAY, odd="the coins were taken twice").run()
    assert [f["title"] for f in out.findings] == ["Tiền bị trừ hai lần"] and not out.findings[0]["sure"]


# ---------------------------------------------------------------- Android, with a pretended cable

ADB = """#!{python}
import sys, os, json, time
from pathlib import Path
here = Path(__file__).parent
a = sys.argv[1:]
with open(here / "said", "a") as f: f.write(json.dumps(a) + chr(10))
if a[0] == "devices": print("List of devices attached\\n" + (here / "devices").read_text()); sys.exit()
a = a[2:]
line = " ".join(a)
if a[0] == "install" and (here / "foreign").exists(): sys.exit("INSTALL_FAILED_UPDATE_INCOMPATIBLE")
if a[0] == "exec-out":
    from PIL import Image; import io; o = io.BytesIO(); Image.effect_noise((2400, 1080), 40).convert("RGB").save(o, "PNG"); sys.stdout.buffer.write(o.getvalue())
if a[0] == "logcat" and "-c" not in a:
    print("E/Unity   ( 9): NullReferenceException: Object reference not set", flush=True); print("E/AndroidRuntime( 9): FATAL EXCEPTION: main", flush=True); time.sleep(30)
if "pidof" in a and not (here / "dead").exists(): print("4711")
if "sys.boot_completed" in line and (here / "on").exists(): print("1")
if a[:2] == ["emu", "kill"]: (here / "on").unlink()
if "meminfo" in line: print("TOTAL PSS:   512000   TOTAL RSS: 700000")
"""


@pytest.fixture
def cable(tmp_path, monkeypatch):
    import sys

    adb = tmp_path / "adb"
    adb.write_text(
        ADB.replace("{python}", sys.executable)
        if " " not in sys.executable
        else "#!/bin/sh\nexec '" + sys.executable + '\' "$0.py" "$@"\n'
    )
    (tmp_path / "adb.py").write_text(ADB)
    adb.chmod(0o755)
    (tmp_path / "devices").write_text("R58M\tdevice usb:1 model:SM_A515F device:a51\n")
    monkeypatch.setattr(bundle, "_tool", lambda name: str(adb))
    monkeypatch.setattr(emulator, "sdk", lambda: tmp_path / "sdk")
    (tmp_path / "out").mkdir()
    phone = device.Android({"id": "com.t.game", "platform": "android", "activity": "com.t.Main"}, tmp_path / "out")
    return phone, tmp_path, lambda: [" ".join(json.loads(l)) for l in (tmp_path / "said").read_text().splitlines()]


async def test_an_android_phone_is_played(cable):
    phone, folder, said = cable
    await phone.open()
    assert phone.name == "SM A515F"
    await phone.install(Path("/x/game.apk"))
    await phone.start()
    shot = await phone.shot(folder / "out/s.jpg")
    assert phone.wide and phone.pixels == (2400, 1080) and Image.open(shot).width == 1280
    await phone.tap(0.5, 0.25)
    assert "input swipe 1200 270 1200 270 80" in said()[-1]
    await phone.beat(0.5, 0.5, 0.4, 1.2)
    assert (
        said()[-1].count("input swipe 1200 540") == 3
        and said()[-1].count("sleep 0.4") == 2
        and said()[-1].endswith("wait")
        and "&;" not in said()[-1]
    )
    assert await phone.alive() and (await phone.use())["memory"] == 500
    await phone.shape("tablet")
    for _ in range(60):
        if "FATAL" in (folder / "out/game.log").read_text():
            break
        await asyncio.sleep(0.05)
    assert "NullReferenceException" in phone.log() and phone.crash(0).startswith("E/AndroidRuntime")
    (folder / "dead").touch()
    assert not await phone.alive()
    await phone.close()
    assert any(l.endswith("wm size reset") for l in said()) and not any(
        "uninstall" in l or "pm clear" in l for l in said()
    )


async def test_an_android_phone_that_cannot_be_used_says_why(cable):
    phone, folder, _ = cable
    (folder / "foreign").touch()
    await phone.open()
    with pytest.raises(device.DeviceGone, match="ký bằng khoá khác"):
        await phone.install(Path("/x/game.apk"))
    (folder / "devices").write_text("R58M\tunauthorized usb:1\n")
    assert "Cho phép" in device.ready("android")
    (folder / "devices").write_text("")
    assert "Cắm máy" in device.ready("android")


EMULATOR = """#!/bin/sh
echo "$@" >> "{here}/booted"
sleep 0.3; touch "{here}/on"
while [ -e "{here}/on" ]; do sleep 0.05; done
"""


async def test_our_own_android_is_opened_kept_for_a_while_and_turned_off(cable, monkeypatch, tmp_path):
    phone, folder, said = cable
    (folder / "devices").write_text("")
    program, image = folder / "sdk/emulator/emulator", folder / "sdk" / emulator.IMAGE.replace(";", "/")
    program.parent.mkdir(parents=True)
    image.mkdir(parents=True)
    (image / "system.img").touch()
    program.write_text(EMULATOR.format(here=folder))
    program.chmod(0o755)
    monkeypatch.setenv("REPROOWL_HOME", str(folder / "home"))
    monkeypatch.setattr(emulator, "REST", 0.3)
    assert device.ready("android") == ""
    await phone.open()
    assert phone.simulated and phone.serial == emulator.SERIAL and "-no-window" in (folder / "booted").read_text()
    await phone.install(Path("/x/game.apk"))
    assert [l.split()[2] for l in said()[-2:]] == ["uninstall", "install"]  # a new player each time
    await phone.close()
    await phone.open()  # still on: not opened a second time
    await asyncio.sleep(0.5)
    assert len((folder / "booted").read_text().splitlines()) == 1 and (folder / "on").exists()
    await phone.close()
    for _ in range(100):
        if not emulator.open_now:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)
    assert not (folder / "on").exists() and not emulator.open_now


async def test_a_real_android_comes_before_our_own(cable, monkeypatch):
    phone, folder, _ = cable
    monkeypatch.setattr(emulator, "installed", lambda: True)
    await phone.open()
    assert phone.serial == "R58M" and not phone.simulated


async def test_a_known_fault_in_other_words_is_not_listed_twice(tmp_path):
    from reproowl.core import findings
    from reproowl.core.store import Store

    store = Store(tmp_path / "x.db")
    say = lambda title, key: findings.finding(
        "logic", ["odd", key], title, "P1", "mất 20 xu", {"screen": "shop"}, {"path": [], "check": "claim"}, sure=False
    )
    (first,) = findings.keep(store, "toy", "b1", 1, "AI-TEST", "f", [say("Tiền bị trừ 2 lần", "a")])
    found = [say("Trừ tiền hai lần", "b"), say("Nút hỏng", "c")]
    await findings.recognise(store, Mind(), "toy", found)
    ids = findings.keep(store, "toy", "b2", 2, "AI-TEST", "f", found)
    assert (
        ids[0] == first
        and ids[1] != first
        and store.one("select last_run from issues where id=?", first)["last_run"] == 2
    )


def test_a_white_gap_is_seen_around_the_phones_cut_out():
    dark, other = bytes([30]) * film.CELLS, bytes([90]) * film.CELLS
    white = bytes([0] * 20 + [255] * (film.CELLS - 20))
    page = bytes(255 if i % 6 else 40 for i in range(film.CELLS))  # a light page with text on it
    assert film.flashes([(0, dark), (900, white), (940, other), (1900, other)]) == [1]
    assert film.flashes([(0, dark), (900, page), (940, other), (1900, other)]) == []
    assert (
        film.flashes([(0, dark), (900, white), (1900, other), (2900, other)]) == []
    )  # a white page that stays is a page


def test_a_starting_game_is_empty_in_spite_of_the_phones_own_marks(tmp_path):
    im = Image.new("RGB", (590, 1280), (35, 31, 32))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((200, 20, 390, 75), 27, fill="black")
    d.rectangle((190, 1262, 400, 1269), fill=(80, 80, 80))
    im.save(tmp_path / "a.jpg")
    assert sight.empty(tmp_path / "a.jpg")
    d.rectangle((60, 560, 530, 650), fill="orange")
    im.save(tmp_path / "b.jpg")
    assert not sight.empty(tmp_path / "b.jpg")


def test_what_the_game_is_learned_from_shows_no_opening_picture(tmp_path):
    """The phone fades from its own picture into the game: the AI once took the game for another one because of that."""
    game = Image.new("RGB", (360, 780), (120, 200, 240))
    ImageDraw.Draw(game).rectangle((60, 500, 300, 560), fill="orange")
    icon = Image.new("RGB", game.size, (30, 30, 30))
    drawn = [Image.blend(icon, game, k) for k in (0.4, 0.8, 1, 1, 1)]

    async def shot(name=""):
        to = tmp_path / f"{5 - len(drawn)}.png"
        drawn.pop(0).save(to)
        play.taken = to
        return to

    async def go():
        await play._settled(await shot())

    play = touch.TouchPlay.__new__(touch.TouchPlay)
    play._shot = shot
    asyncio.run(go())
    assert play.taken.name == "3.png"  # the second one that shows the game alone


def test_a_screen_that_waits_behind_a_box_is_dark_on_purpose(tmp_path):
    page = Image.new("RGB", (400, 800), (50, 130, 170))
    d = ImageDraw.Draw(page)
    d.text((100, 80), "MANGO FARM", fill="white", font_size=30)
    page.save(tmp_path / "page.png")
    behind = Image.blend(page, Image.new("RGB", page.size), 0.6)
    ImageDraw.Draw(behind).rectangle((40, 300, 360, 500), fill=(40, 60, 90))
    ImageDraw.Draw(behind).text((100, 380), "SOUND", fill=(60, 80, 110), font_size=30)
    behind.save(tmp_path / "behind.png")
    title, faint = [0.2, 0.08, 0.8, 0.16], [0.2, 0.46, 0.6, 0.54]
    assert sight.dimmed(tmp_path / "behind.png", title, [tmp_path / "page.png"])
    assert not sight.dimmed(tmp_path / "behind.png", faint, [tmp_path / "page.png"])  # faint in the box itself
    assert not sight.dimmed(tmp_path / "page.png", title, [tmp_path / "page.png"])


def test_on_a_wide_screen_the_place_of_a_press_is_asked_for_by_itself(tmp_path, monkeypatch):
    play, asked = touch.TouchPlay.__new__(touch.TouchPlay), []
    play.mind, play.folder, play.phone = None, tmp_path, type("P", (), {"wide": True})()
    play._last_shot = lambda: "now.jpg"

    async def find(mind, what, picture):
        asked.append(what)
        return {"BACK": [0.1, 0.91], "PLAY": [0.9, 0.2]}.get(what)

    monkeypatch.setattr(touch.ask, "find", find)
    press = lambda *a: asyncio.run(play._exactly(*a))
    assert press("BACK", [0.1, 0.83]) == [0.1, 0.91]
    assert press("PLAY", [0.28, 0.64]) == [0.28, 0.64]  # another button of that name
    assert press("the sky", [0.5, 0.5]) == [0.5, 0.5]
    play.phone.wide = False
    assert press("BACK", [0.1, 0.83]) == [0.1, 0.83] and len(asked) == 3


def test_what_unity_writes_on_every_start_is_no_fault():
    probe = (
        'Didn\'t find class "com.google.android.play.core.assetpacks.AssetPackManager" on path: DexPathList[[zip file'
    )
    assert not touch.TROUBLE.match(f"E/Unity   ( 2728): java.lang.ClassNotFoundException: {probe}")
    assert touch.TROUBLE.match('E/Unity   ( 2728): java.lang.ClassNotFoundException: Didn\'t find class "com.my.Shop"')
    assert touch.TROUBLE.match("E/Unity   ( 2728): NullReferenceException: Object reference not set")


def test_the_calls_of_a_native_crash_are_kept_and_the_emulators_own_is_told_apart(tmp_path):
    registers = [f"F/DEBUG   (7):     x{k}  0000007992538084" for k in range(20)]
    calls = [
        "F/DEBUG   (7):       #00 pc 0001350a0  /vendor/lib64/hw/vulkan.ranchu.so (vk_common_SetDebugUtilsObjectNameEXT+28)",
        "F/DEBUG   (7):       #01 pc 0011d3704  /data/app/x/lib/arm64/libunity.so (Thread::RunThreadWrapper+4)",
    ]
    (tmp_path / "game.log").write_text("\n".join(["F/libc (7): Fatal signal 11 (SIGSEGV)", *registers, *calls]))
    phone = device.Android.__new__(device.Android)
    phone.folder = tmp_path
    said = phone.crash(0)
    assert said.splitlines()[1:] == calls and touch.GLITCH.search(said)
    assert not touch.GLITCH.search("\n".join(calls[1:]))


def test_a_small_answer_beside_a_number_that_ticks_by_itself(tmp_path):
    def page(name, clock, count, light=False):
        im = Image.new("RGB", (360, 780), (40, 90, 140))
        d = ImageDraw.Draw(im)
        d.rectangle((40, 60, 40 + clock, 80), fill="white")
        d.rectangle((40, 160, 40 + count, 180), fill="white")
        im.save(tmp_path / name, quality=88)
        return tmp_path / name

    calm, before = page("a.jpg", 60, 20), page("b.jpg", 90, 20)
    assert film.answered(calm, before, page("c.jpg", 90, 34))
    assert not film.answered(calm, before, page("d.jpg", 100, 20))  # only the clock went on
    assert not film.answered(calm, before, before)


async def test_a_slow_server_does_not_eat_the_test_and_blind_repeats_are_named(play):
    p = play(way=WAY)
    p.budget, before = 60, p.clock.now()
    p._spare(4)
    p._spare(25)
    assert abs(before - p.clock.now() - 20) < 1
    p._spare(500)
    assert p.spared == 60  # never more than the test itself
    p.history = ["1. chính: 34/65 -> tap pháo đỏ: the screen changed"] * 3
    assert "pháo đỏ" in p._again(0) and not p._again(1)


async def test_small_buttons_are_one_problem_for_the_whole_game(play, monkeypatch):
    async def controls(*a):
        return [{"name": n, "box": [0.3, y, 0.7, y + 0.02]} for n, y in (("SIGN IN", 0.3), ("GUEST", 0.5))] + [
            {"name": "PLAY", "box": [0.3, 0.7, 0.7, 0.78]}
        ]

    monkeypatch.setattr(touchmind, "controls", controls)
    p = play(way=WAY)
    monkeypatch.setattr(Phone, "points", (393, 852), raising=False)
    found = [f for f in (await p.run()).findings if f["key"][0] == "small"]
    assert (
        len(found) == 1
        and "màn menu" in found[0]["what"]
        and "SIGN IN" in found[0]["what"]
        and "GUEST" in found[0]["what"]
        and "PLAY" not in found[0]["what"]
    )


async def test_a_world_of_depth_is_walked_and_held_against_real_life(play, monkeypatch):
    seen = []

    async def turn(*a, **k):
        seen.append(a[-1])
        n = len(seen)
        return {
            "screen": "phố",
            "now": "9 m",
            "why": "đi",
            "act": "push" if n < 3 else "wait",
            "what": "cần",
            "at": [150, 700],
            "to": [150, 600],
            "seconds": 3,
            "every": 0,
            "look_up": "",
            "odd": "",
            "done": n > 3,
            "stuck": False,
            "world": True,
        }

    async def unreal(self, p, parts, names):
        return [{"thing": "chair", "what": "hangs in the air", "box": [0.1, 0.1, 0.3, 0.3]}]

    async def doubted(self, p, views, names):
        return {
            "thing": "Cái ghế",
            "place": "giữa phố",
            "usual": "đứng trên đất",
            "fault": "in the air",
            "votes": "2/2",
        }

    monkeypatch.setattr(touchmind, "turn", turn)
    monkeypatch.setattr(Mind, "unreal", unreal, raising=False)
    monkeypatch.setattr(Mind, "doubted", doubted, raising=False)
    monkeypatch.setattr(Phone, "deep", True)
    p = play()
    p.mind.k = {"about": "A town", "features": [], "real_time": False, "three_d": True}
    out = await p.run()
    assert seen[0] is True and "đẩy cần điều khiển lên và giữ 3 giây" in [
        touch.findings.step(s) for s in out.findings[0]["recipe"]["path"]
    ] + [touch.findings.step({"push": {"from": [0.1, 0.7], "to": [0.1, 0.6], "seconds": 3}})]
    assert [f["title"] for f in out.findings if f["key"][0] == "unreal"] == ["Cái ghế: lơ lửng, không có gì đỡ"]
    sent = []

    async def touch_(self, fingers):
        sent.extend(fingers)

    monkeypatch.setattr(Phone, "touch", touch_)
    await Phone({"id": "x"}, p.folder).push([0.15, 0.7], [0.15, 0.6], 3)
    assert (
        sent[0][0]["y"] == 0.7
        and sent[0][5]["y"] == pytest.approx(0.6)
        and sent[0][-1] == {"t": 3, "x": 0.15, "y": 0.6}
    )  # out at once, then kept there


def room(path, turn=0.0):
    """A wall with marks of its own, seen by an eye that turned `turn` widths to the right."""
    im = Image.new("RGB", (900, 420), (120, 110, 90))
    d = ImageDraw.Draw(im)
    for k, (x, w, c) in enumerate(
        (
            (-700, 90, 30),
            (-420, 60, 200),
            (-150, 120, 60),
            (120, 40, 230),
            (300, 130, 20),
            (560, 70, 180),
            (800, 100, 50),
            (1100, 80, 210),
            (1350, 140, 40),
        )
    ):
        d.rectangle((x - turn * 900, 40 + 17 * k, x + w - turn * 900, 260 + 9 * k), fill=(c, c, c))
    im.save(path, quality=90)
    return path


def test_how_far_a_view_turned(tmp_path):
    a = room(tmp_path / "a.jpg")
    assert film.turned(a, room(tmp_path / "b.jpg", 0.2)) == pytest.approx(0.2, abs=0.02)
    assert film.turned(a, room(tmp_path / "c.jpg", -0.3)) == pytest.approx(-0.3, abs=0.02)


async def test_looking_at_a_point_learns_how_the_game_turns(play, monkeypatch):
    p = play()
    p.folder.mkdir()
    p.session, eye = touch.Seat(p.folder), [0.0]
    p.phone = Phone({"id": "x"}, p.folder)

    async def swipe(self, a, b, seconds=0):
        eye[0] -= (b[0] - a[0]) * 2.2  # this game turns against the finger

    async def shot(self, to):
        return room(to, eye[0])

    monkeypatch.setattr(Phone, "swipe", swipe)
    monkeypatch.setattr(Phone, "shot", shot)
    await p._shot()
    await p._look(0.8, 0.5)
    assert p.turns < -1.5 and eye[0] == pytest.approx(0.3, abs=0.06)
    await p._look(0.2, 0.5)
    assert eye[0] == pytest.approx(0, abs=0.08)


def test_a_text_that_can_be_read_in_full_is_not_cut():
    assert touchmind.whole("LEVEL 01", "Level 01") and touchmind.whole("Tương\ntác", "Tương tác")
    assert not touchmind.whole("FARM S", "FARM SHOP") and not touchmind.whole("", "")


async def test_time_that_is_left_is_used_for_new_tasks(play, monkeypatch):
    asked = []

    async def missions(mind, p, shelf, b, features, wish, most, tried=(), screens=(), pictures=()):
        asked.append((list(tried), list(screens)))
        return (
            [{"goal": f"task {len(asked)}", "right": "", "title": f"Việc {len(asked)}", "why": "", "card": ""}]
            if len(asked) < 3
            else []
        )

    monkeypatch.setattr(touchmind, "missions", missions)
    out = await play(way=WAY, body={"auto": {"seconds": 400}}).run()
    assert [m["title"] for m in out.data["missions"]][:2] == ["Việc 1", "Việc 2"] and len(asked) == 3
    assert asked[0] == ([], []) and asked[2][0] == ["task 1: held", "task 2: held"] and asked[1][1]


def test_two_languages_need_a_text_of_each():
    from reproowl.brain.touchmind import mixed

    assert mixed(
        {"main": "Vietnamese", "main_texts": ["Bắt đầu chơi"], "other": "English", "other_texts": ["Tap to continue"]}
    )
    assert not mixed({"main": "English", "main_texts": ["TAP TO CONTINUE"], "other": "none", "other_texts": []})
    assert not mixed({"main": "English", "main_texts": ["PLAY"], "other": "Vietnamese", "other_texts": []})
    assert not mixed({"main": "English", "main_texts": ["PLAY"], "other": "English", "other_texts": ["TAP"]})


async def test_a_loss_is_judged_by_what_stood_there_before_it(play, monkeypatch):
    asked = []

    async def kept(mind, p, shelf, what, before, after):
        asked.append((what, before != after))
        return {"answer": "held", "observed": "còn đủ", "before": "", "after": "", "title": ""}

    monkeypatch.setattr(touchmind, "kept", kept)
    for check in ("kept", "claim"):  # `claim`: how such a loss was written down before
        p = play(
            body={
                "again": {
                    "recipe": {
                        "path": [{"tap": {"ui": "STORE", "at": [0.5, 0.8]}}, {"relaunch": 1}],
                        "check": check,
                        "question": "mất 160 xu",
                    }
                }
            }
        )
        await p.run()
        assert p.again["still"] is False and asked.pop() == ("the game was closed for good and opened again", True)


async def test_a_broken_line_to_the_ai_costs_one_question_and_not_the_test(tmp_path):
    from reproowl.brain.mind import Mind as Real
    from reproowl.core.store import Store

    class ReadError(Exception):
        pass

    class Shaky:
        name, sharp, deep, breaks = "x", True, False, 1

        async def think(self, *a, **k):
            if self.breaks:
                self.breaks -= 1
                raise ReadError()
            return {"ok": "yes"}, {}

    ai = Shaky()
    m = Real(Store(tmp_path / "x.db"), ai)
    schema = {"type": "object", "properties": {"ok": {"type": "string"}}, "required": ["ok"]}
    assert await m.ask("judge", "s", "u", schema) == {"ok": "yes"}
    ai.breaks = 2
    with pytest.raises(RuntimeError, match="Mất kết nối"):
        await m.ask("judge", "s", "u", schema)


async def test_a_press_beside_an_open_box_is_no_dead_button():
    class Eye:
        def __init__(self, *open_):
            self.open = iter(open_)

        async def ask(self, *a, **k):
            return {"open": next(self.open), "title": "PAUSED", "box": [150, 300, 850, 700]}

    assert await touchmind.behind(Eye(True, True), ["a", "b"], [0.9, 0.08])
    assert not await touchmind.behind(Eye(True, True), ["a", "b"], [0.5, 0.5])  # a button of the box itself
    assert not await touchmind.behind(Eye(False, True), ["a", "b"], [0.9, 0.08])  # the box is the answer to the press


async def test_one_button_that_ends_the_game_is_one_problem_with_or_without_a_report(play, monkeypatch):
    told = iter(["Exception\nabort_message", "", "", "", "Other\nframe 2"])
    monkeypatch.setattr(Phone, "crash", lambda self, since: next(told, ""))

    async def two(*a, **k):
        return [{"goal": g, "right": "it opens", "title": g, "why": "để thử", "card": ""} for g in ("one", "two")]

    monkeypatch.setattr(touchmind, "missions", two)
    p = play(["crash"], way=[("STORE", 800, "tap")] * 6)
    out = await p.run()
    crashes = [f for f in out.findings if f["recipe"]["check"] == "crash"]
    assert p.crashes > 1 and len(crashes) == 1


async def test_of_two_presses_in_one_go_the_one_that_ended_the_game_is_named(play, monkeypatch):
    """As in a real run: DAILY GIFT ended the game, and CLOSE, pressed a second later, was blamed as a crash of its own."""
    p = play(["crash"], way=[])
    turns = iter([{"what": "STORE", "y": 800, "then": "CLOSE", "then_at": [500, 850], "then_after": 1}])

    async def turn(*a, **k):
        t = next(turns, {"what": "", "y": 0, "then": "", "then_at": [0, 0], "then_after": 0})
        return {
            "screen": "Menu",
            "now": "",
            "why": "thử",
            "act": "tap" if t["what"] else "wait",
            "what": t["what"],
            "at": [500, t["y"]],
            "to": [500, t["y"]],
            "seconds": 1,
            "every": 0.3,
            "look_up": "",
            "odd": "",
            "done": not t["what"],
            "stuck": False,
            **{k: t[k] for k in ("then", "then_at", "then_after")},
        }

    monkeypatch.setattr(touchmind, "turn", turn)
    out = await p.run()
    assert [f["title"] for f in out.findings if f["recipe"]["check"] == "crash"] == ["Game tự thoát khi bấm STORE"]


async def test_a_button_that_ends_the_game_is_named_to_the_ai_and_the_last_checks_find_the_game_open(play, monkeypatch):
    """As in a real run: the AI pressed DAILY GIFT until the game was not opened any more, and the picture "before closing" showed the phone's own home screen."""
    hints, turn = [], touchmind.turn

    async def told(*a, **k):
        hints.append(a[11])
        return await turn(*a, **k)

    monkeypatch.setattr(touchmind, "turn", told)
    p = play(["crash"], way=[("STORE", 800, "tap"), ("", 0, "done")] + [("STORE", 800, "tap")] * 12)
    p.crashes, shot = 4, p._shot

    async def seen(name=""):
        assert name != "truoc" or p.phone.up
        return await shot(name)

    monkeypatch.setattr(p, "_shot", seen)
    out = await p.run()
    assert [m["title"] for m in out.data["missions"]][-2:] == ["Bấm Home rồi quay lại", "Tắt hẳn rồi mở lại"]
    assert p.deadly == ["STORE"] and "STORE" in p._tempo()


async def test_one_place_in_the_code_is_one_crash_whatever_was_pressed(play, monkeypatch):
    monkeypatch.setattr(
        Phone, "crash", lambda self, since: f"EXC_CRASH\nlibc++abi.dylib abort\nFarm -[Farm gift]{device.OWN}"
    )

    async def two(*a, **k):
        return [{"goal": g, "right": "it opens", "title": g, "why": "để thử", "card": ""} for g in ("one", "two")]

    monkeypatch.setattr(touchmind, "missions", two)
    p = play(
        ["crash"],
        way=[("STORE", 800, "tap"), ("SETTINGS", 700, "tap"), ("STORE", 800, "tap"), ("SETTINGS", 700, "tap")],
    )
    crashes = [f for f in (await p.run()).findings if f["recipe"]["check"] == "crash"]
    assert p.crashes > 1 and len(crashes) == 1 and crashes[0]["what"].endswith("Farm -[Farm gift]")


async def test_a_flash_belongs_to_the_press_before_it_and_not_to_the_last_of_the_film(play, monkeypatch):
    """As in a real run: the shop flashed when it opened, the film ended eight presses later, and it was told twice with a way that led through Home."""
    p = play(["flash"])
    p.about = {"platform": "ios", "id": "com.t"}
    p.phone = Phone(p.about, p.folder, "")
    p.folder.mkdir(exist_ok=True)
    p.session = touch.Seat(p.folder)
    path = [
        {"tap": {"ui": "SHOP", "at": [0.3, 0.8]}, "on": "home"},
        {"pause": 1},
        {"tap": {"ui": "CLOSE", "at": [0.5, 0.9]}},
        {"home": 8},
    ]
    monkeypatch.setattr(film, "plain", lambda cells: "plain 4")
    for reel in (1, 2):
        await p._check_reel(reel, None, path, "shop", [(0.02, 1, "SHOP"), (1.1, 3, "CLOSE")])
    assert not p.mishaps, p.mishaps
    (f,) = p.found.values()
    await p._check_reel(3, None, path, "shop", [(0.02, 3, "CLOSE")])
    assert len(p.found) == 1 and f["what"].endswith(
        "cũng thấy khi bấm CLOSE"
    )  # one white picture at two places is one fault
    assert f["title"].endswith("khi bấm SHOP") and f["recipe"]["path"] == path[:1] and f["spot"]["screen"] == "home"


def test_the_films_xcode_leaves_behind_are_swept_away(tmp_path):
    films, other = (
        tmp_path / "U1/data/Containers/Data/InternalDaemon/D/tmp/Attachments",
        tmp_path / "U2/data/Containers/Data/InternalDaemon/D/tmp/Attachments",
    )
    for d in (films, other):
        d.mkdir(parents=True)
        (d / "A").write_bytes(b"x")
    (films / "B").write_bytes(b"x" * 3_000_000)
    assert 0.002 < device.weight("U1", tmp_path) < 0.01
    device.sweep("U1", tmp_path)
    assert not list(films.iterdir()) and list(other.iterdir())


async def test_a_press_waits_for_the_one_before_it(monkeypatch):
    s, tries = device.Simulator.__new__(device.Simulator), []

    async def ask(**k):
        tries.append(1)
        if len(tries) < 3:
            raise device.DeviceGone("Ngón tay: only one gesture can be performed at a time.")
        return {}

    async def rest(s):
        pass

    monkeypatch.setattr(device.asyncio, "sleep", rest)
    s.ask, s._at = ask, lambda x, y: (x, y)
    await s.touch([[{"t": 0, "x": 0.5, "y": 0.5}]])
    assert len(tries) == 3


async def test_what_the_closer_look_rejects_is_not_called_broken_in_the_report(play, monkeypatch):
    async def weigh(self, *a):
        return {"answer": "broken", "because": "x", "title": "Nút sai", "observed": "OFF thành ON"}

    monkeypatch.setattr(Mind, "weigh", weigh)
    for real, verdict_ in ((True, "broken"), (False, "unclear")):

        async def honest(*a):
            return {
                "real": real,
                "title": "Nút sai",
                "observed": "x",
                "usual": "y",
                "kind": "logic",
                "severity": "P2",
                "rule": "đã tắt sẵn",
            }

        monkeypatch.setattr(touchmind, "honest", honest)
        out = await play(way=[("STORE", 800, "tap")]).run()
        assert out.data["missions"][0]["verdict"] == verdict_


async def test_a_press_named_but_taken_for_done_is_made(play, monkeypatch):
    async def weigh(self, p, goal, right, log, *a):
        return {
            "answer": "held" if any("BUY" in l and "->" in l for l in log) else "unclear",
            "because": "chưa thấy bấm",
            "title": "",
            "observed": "",
        }

    monkeypatch.setattr(Mind, "weigh", weigh)

    async def turn(*a, **k):
        return (
            {
                "screen": "Shop",
                "now": "31 xu",
                "why": "mua",
                "act": "tap",
                "what": "BUY",
                "at": [500, 500],
                "to": [500, 500],
                "seconds": 0,
                "every": 0,
                "look_up": "",
                "odd": "",
                "done": turn.n > 0,
                "stuck": False,
            }
            if turn.step()
            else None
        )

    turn.n = -1

    def step():
        turn.n += 1
        return True

    turn.step = step

    async def opening(*a, **k):
        r = await turn(*a, **k)
        return {**r, "what": "SHOP"} if turn.n == 0 else r

    monkeypatch.setattr(touchmind, "turn", opening)
    p = play()
    out = await p.run()
    assert out.data["missions"][0]["verdict"] == "held" and sum("tap BUY" in h for h in p.history) == 1
