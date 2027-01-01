"""
A phone to try a finished build on, seen and touched from outside: an iPhone or iPad simulated by Xcode, an Android phone on a cable, or one simulated by us.
Places on the screen are given as 0 to 1 across the picture as it is held, whatever the phone. The game needs no code for this.
"""

import asyncio
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
from pathlib import Path

from PIL import Image

from reproowl import paths
from reproowl.targets import bundle, emulator

XCODE = Path("/Applications/Xcode.app/Contents/Developer")
SHAPES = {
    "iphone": ("ReproOwl iPhone", ("iPhone-17", "iPhone-16", "iPhone-15")),
    "small": ("ReproOwl iPhone nhỏ", ("iPhone-17e", "iPhone-SE-3rd-generation", "iPhone-16e")),
    "ipad": (
        "ReproOwl iPad",
        ("iPad-Pro-13-inch-M5-12GB", "iPad-Pro-13-inch-M5", "iPad-Pro-13-inch-M4-8GB", "iPad-Air-13-inch-M4"),
    ),
}
LARGE = 6  # gigabytes: beyond that a simulated phone of ours is made blank again when it rests
OWN = "  (trong game)"  # marks the lines of a crash report that are the game's own code
WIDTHS = {"small": "1080x1920", "tall": "1080x2520", "tablet": "1600x2560"}  # what one Android phone can pretend to be


REST = 90  # seconds a simulated phone waits for the next try


class DeviceGone(Exception):
    """The phone, or our finger on it, does not answer. Says nothing about the game."""


async def run(*command, timeout=60.0, check=True) -> bytes:
    p = await asyncio.create_subprocess_exec(
        *map(str, command),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(p.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as e:
        if p.returncode is None:
            p.kill()
            await p.wait()
        if isinstance(e, asyncio.CancelledError):
            raise
        raise DeviceGone(f"{Path(str(command[0])).name} không trả lời sau {timeout:.0f} giây")
    if check and p.returncode:
        raise DeviceGone((err or out).decode("utf-8", "replace").strip()[-300:] or f"{command[0]} lỗi {p.returncode}")
    return out


def source(name: str) -> Path:
    return paths.ROOT / "apps/phone" / name


async def frames_tool() -> Path:
    """Splits a video into pictures. Built once from its source with the compiler that comes with Xcode."""
    code = source("frames.m")
    tool = paths.home() / "tools" / f"frames-{hashlib.sha256(code.read_bytes()).hexdigest()[:10]}"
    if not tool.exists():
        tool.parent.mkdir(parents=True, exist_ok=True)
        await run("xcrun", "clang", "-fobjc-arc", "-fmodules", "-O2", "-o", f"{tool}.new", code, timeout=120)
        os.replace(f"{tool}.new", tool)
    return tool


class Handset:
    """What every phone can do."""

    platform, wide, name = "", False, ""
    recorder = None
    simulated = True  # its speed says nothing about a real phone
    can_rotate_shape: tuple = ()

    def __init__(self, about: dict, folder: Path):
        self.about, self.folder, self.app = about, folder, about["id"]
        self.log_at, self.last, self.lies = 0, None, {}

    async def film(self, to: Path):
        raise NotImplementedError

    async def cut(self) -> Path | None:
        raise NotImplementedError

    async def frames(self, video: Path, into: Path, longest: int, every: float) -> list[tuple[int, Path]]:
        """[(milliseconds, picture)], the right way up."""
        into.mkdir(parents=True, exist_ok=True)
        await run(await frames_tool(), video, into, longest, every, timeout=90)
        shots = [(int(f.stem[2:]), f) for f in sorted(into.glob("f-*.jpg"))]
        if shots and self.last:
            by = await asyncio.to_thread(self._lie, [f for _, f in shots])
            if by:
                await asyncio.to_thread(_turn, [f for _, f in shots], by)
        return shots

    def _lie(self, files: list[Path]) -> int:
        """How far a film has to be turned. Recorders lay it down in ways of their own, so it is compared with a picture of the screen; what is once seen clearly holds from then on."""
        with Image.open(files[0]) as im:
            frame_wide = im.width > im.height
        key = (frame_wide, self.wide)
        if key in self.lies:
            return self.lies[key]

        def lean(file, by):
            """What of a picture is not the same upside down."""
            with Image.open(file) as im:
                dots = im.convert("L").rotate(by, expand=True).resize((64, 64), Image.BOX).tobytes()
            return [a - b for a, b in zip(dots, reversed(dots))]

        first, other = (0, 180) if frame_wide == self.wide else (90, -90)
        true, best = lean(self.last, 0), 0.0
        for f in (files[0], files[-1]):
            seen = lean(f, first)
            size = (sum(a * a for a in true) * sum(b * b for b in seen)) ** 0.5
            fits = sum(a * b for a, b in zip(true, seen)) / size if size else 0.0
            best = max(best, fits, key=abs)
        by = other if best < 0 else first
        if abs(best) > 0.7:
            self.lies[key] = by
        return by

    async def tap(self, x: float, y: float, hold=0.08):
        await self.touch([[{"t": 0, "x": x, "y": y}, {"t": hold, "x": x, "y": y}]])

    async def swipe(self, a, b, seconds=0.35):
        steps = max(4, int(seconds * 30))
        await self.touch(
            [
                [
                    {
                        "t": seconds * i / steps,
                        "x": a[0] + (b[0] - a[0]) * i / steps,
                        "y": a[1] + (b[1] - a[1]) * i / steps,
                    }
                    for i in range(steps + 1)
                ]
            ]
        )

    async def push(self, a, b, seconds: float):
        """A stick on the screen: from its middle to one side, and kept there."""
        await self.touch(
            [
                [
                    {"t": 0, "x": a[0], "y": a[1]},
                    *(
                        {"t": 0.05 * i, "x": a[0] + (b[0] - a[0]) * i / 5, "y": a[1] + (b[1] - a[1]) * i / 5}
                        for i in range(1, 6)
                    ),
                    *({"t": 0.25 + (seconds - 0.25) * i / 10, "x": b[0], "y": b[1]} for i in range(1, 11)),
                ]
            ]
        )

    async def beat(self, x: float, y: float, every: float, seconds: float, hold=0.06):
        await self.touch(
            [
                [{"t": i * every, "x": x, "y": y}, {"t": i * every + min(hold, every / 2), "x": x, "y": y}]
                for i in range(max(1, round(seconds / every)))
            ]
        )


def weight(udid: str, root: Path | None = None) -> float:
    """Gigabytes a simulated phone takes on the Mac's own disk."""
    total = 0
    for folder, _, files in os.walk((root or Path.home() / "Library/Developer/CoreSimulator/Devices") / udid):
        for f in files:
            try:
                total += os.lstat(os.path.join(folder, f)).st_blocks * 512
            except OSError:
                continue
    return total / 1e9


def sweep(udid: str, root: Path | None = None):
    """Xcode films every session of the finger and leaves the films inside the simulator, up to a gigabyte each. Only called for ReproOwl's own simulators."""
    for folder in ((root or Path.home() / "Library/Developer/CoreSimulator/Devices") / udid).glob(
        "data/Containers/Data/InternalDaemon/*/tmp/Attachments"
    ):
        for f in folder.iterdir():
            if f.is_file():
                f.unlink(missing_ok=True)


def _turn(files: list[Path], by: int):
    for f in files:
        with Image.open(f) as im:
            im.rotate(by, expand=True).save(f, "JPEG", quality=85)


# ---------------------------------------------------------------- iPhone and iPad, simulated


class Simulator(Handset):
    """Apple's own simulated device. It is made for ReproOwl alone, so nobody's other simulators are touched."""

    platform = "ios"
    warm: dict = {}  # simulated phones left on for the next try, with the finger still on them: starting both takes most of a minute

    def __init__(self, about: dict, folder: Path, shape="iphone"):
        super().__init__(about, folder)
        self.shape, self.udid, self.hand, self.port, self.token = shape, "", None, 0, secrets.token_hex(8)
        self.console = self.pid = None
        self.points, self.pixels, self.held = (0, 0), (0, 0), 1

    @staticmethod
    def ready() -> str:
        """Why it cannot be used here, or nothing."""
        if not XCODE.is_dir():
            return "Cần cài Xcode để chạy bản iOS trên máy này"
        done = subprocess.run(["xcrun", "simctl", "list", "runtimes", "-j"], capture_output=True, text=True)
        if done.returncode or not any(
            r.get("isAvailable") and "iOS" in r["name"] for r in json.loads(done.stdout or "{}").get("runtimes", [])
        ):
            return "Xcode chưa có iOS Simulator. Mở Xcode, vào Settings > Components rồi tải iOS."
        return ""

    async def open(self, say=lambda t: None):
        title, kinds = SHAPES[self.shape]
        listed = json.loads(await run("xcrun", "simctl", "list", "-j", timeout=40))
        mine = next(
            (d for ds in listed["devices"].values() for d in ds if d["name"] == title and d.get("isAvailable")), None
        )
        if mine is None:
            known = {t["identifier"].split(".")[-1]: t["identifier"] for t in listed["devicetypes"]}
            kind = next((known[k] for k in kinds if k in known), None) or next(
                i for n, i in known.items() if n.startswith("iPad" if self.shape == "ipad" else "iPhone")
            )
            self.udid = (await run("xcrun", "simctl", "create", title, kind)).decode().strip()
            mine = {"state": "Shutdown", "deviceTypeIdentifier": kind}
        else:
            self.udid = mine["udid"]
        self.name = next(
            (t["name"] for t in listed["devicetypes"] if t["identifier"] == mine.get("deviceTypeIdentifier")), title
        )
        say(f"Mở {self.name} giả lập")
        await emulator.cool()
        for other in [u for u in self.warm if u != self.udid]:
            await Simulator.cool(other)
        if kept := self.warm.pop(self.udid, None):
            kept["timer"].cancel()
            self.hand, self.port, self.token = kept["hand"], kept["port"], kept["token"]
            try:
                size = await self.ask(op="size", timeout=8)
                self.points = (size["width"], size["height"])
                return
            except (OSError, ValueError, DeviceGone):
                self.warm[self.udid] = kept
                await Simulator.cool(self.udid)
                self.token = secrets.token_hex(8)
        await run("xcrun", "simctl", "bootstatus", self.udid, "-b", timeout=240)
        try:
            await self._grow_hand(say)
        except (
            DeviceGone
        ):  # it happens when a simulator is worn out or another tool held on to it; started anew it works
            say("Máy giả lập không nhận ngón tay, khởi động lại máy")
            if self.hand and self.hand.returncode is None:
                self.hand.kill()
                await self.hand.wait()
            await run("xcrun", "simctl", "shutdown", self.udid, check=False)
            await run("xcrun", "simctl", "bootstatus", self.udid, "-b", timeout=240)
            await self._grow_hand(say)
        size = await self.ask(op="size")
        self.points = (size["width"], size["height"])

    async def _build_hand(self) -> Path:
        """The finger, put together from its source: Apple's empty test runner with our one test in it."""
        code, platform = source("hand.m"), XCODE / "Platforms/iPhoneSimulator.platform"
        version = (await run("xcodebuild", "-version")).split()[-1]
        made = paths.home() / "tools" / f"hand-{hashlib.sha256(code.read_bytes() + version).hexdigest()[:10]}"
        if (made / "hand.xctestrun").exists():
            return made
        import plistlib

        new = made.with_suffix(".new")
        shutil.rmtree(new, ignore_errors=True)
        app, test = new / "Hand-Runner.app", new / "Hand-Runner.app/PlugIns/Hand.xctest"
        shutil.copytree(platform / "Developer/Library/Xcode/Agents/XCTRunner.app", app)
        test.mkdir(parents=True)
        info = plistlib.loads((app / "Info.plist").read_bytes())
        names = {
            "$(WRAPPEDPRODUCTNAME)": "XCTRunner",
            "$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)": "app.reproowl.hand.xctrunner",
        }
        (app / "Info.plist").write_bytes(
            plistlib.dumps({k: names.get(v, v) if isinstance(v, str) else v for k, v in info.items()})
        )
        (test / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleExecutable": "Hand",
                    "CFBundleIdentifier": "app.reproowl.hand",
                    "CFBundleName": "Hand",
                    "CFBundlePackageType": "BNDL",
                    "CFBundleVersion": "1",
                    "CFBundleShortVersionString": "1.0",
                    "CFBundleInfoDictionaryVersion": "6.0",
                    "MinimumOSVersion": "17.0",
                    "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
                }
            )
        )
        sdk = (await run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path")).decode().strip()
        await run(
            "xcrun",
            "clang",
            "-fobjc-arc",
            "-fmodules",
            "-w",
            "-target",
            "arm64-apple-ios17.0-simulator",
            "-isysroot",
            sdk,
            f"-F{platform}/Developer/Library/Frameworks",
            f"-L{platform}/Developer/usr/lib",
            "-bundle",
            "-framework",
            "XCTest",
            "-framework",
            "XCUIAutomation",
            "-framework",
            "Foundation",
            "-o",
            test / "Hand",
            code,
            timeout=120,
        )
        await run("codesign", "-f", "-s", "-", "--timestamp=none", test)
        await run(
            "codesign", "-f", "-s", "-", "--timestamp=none", "--entitlements", app / "RunnerEntitlements.plist", app
        )
        (new / "hand.xctestrun").write_bytes(b"")
        shutil.rmtree(made, ignore_errors=True)
        new.rename(made)
        return made

    async def _grow_hand(self, say):
        import plistlib

        say("Gắn ngón tay của AI vào máy")
        made = await self._build_hand()
        await asyncio.to_thread(sweep, self.udid)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        lib = "__PLATFORMS__/iPhoneSimulator.platform/Developer"
        plan = self.folder / "hand.xctestrun"
        plan.write_bytes(
            plistlib.dumps(
                {
                    "__xctestrun_metadata__": {"FormatVersion": 1},
                    "Hand": {
                        "BlueprintName": "Hand",
                        "ProductModuleName": "Hand",
                        "SystemAttachmentLifetime": "keepNever",
                        "UserAttachmentLifetime": "keepNever",
                        "PreferredScreenCaptureFormat": "screenshots",
                        "IsUITestBundle": True,
                        "TestHostPath": str(made / "Hand-Runner.app"),
                        "UITargetAppPath": str(made / "Hand-Runner.app"),
                        "TestHostBundleIdentifier": "app.reproowl.hand.xctrunner",
                        "TestBundlePath": "__TESTHOST__/PlugIns/Hand.xctest",
                        "TestingEnvironmentVariables": {
                            "DYLD_FRAMEWORK_PATH": f"{lib}/Library/Frameworks:{lib}/Library/PrivateFrameworks",
                            "DYLD_LIBRARY_PATH": f"{lib}/usr/lib",
                        },
                        "EnvironmentVariables": {"OWL_PORT": str(self.port), "OWL_TOKEN": self.token},
                        "TestTimeoutsEnabled": False,
                    },
                }
            )
        )
        with open(self.folder / "hand.log", "wb") as log:
            self.hand = await asyncio.create_subprocess_exec(
                "xcodebuild",
                "test-without-building",
                "-xctestrun",
                str(plan),
                "-destination",
                f"id={self.udid}",
                "-derivedDataPath",
                str(paths.home() / "tools/hand-dd"),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
        for _ in range(100):
            await asyncio.sleep(1)
            if self.hand.returncode is not None:
                break
            try:
                await self.ask(op="state", app=self.app)
                return
            except (OSError, ValueError):
                continue
        raise DeviceGone("Không gắn được ngón tay vào máy giả lập, xem hand.log")

    async def ask(self, timeout=30.0, **body) -> dict:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", self.port), 5)
        try:
            writer.write((json.dumps({"token": self.token, **body}) + "\n").encode())
            await writer.drain()
            answer = json.loads(await asyncio.wait_for(reader.read(), timeout))
        except asyncio.TimeoutError:
            raise DeviceGone("Ngón tay trên máy giả lập không trả lời")
        finally:
            writer.close()
        if answer.get("error"):
            raise DeviceGone(f"Ngón tay: {answer['error']}")
        return answer

    async def install(self, app: Path):
        await run("xcrun", "simctl", "uninstall", self.udid, self.app, check=False)
        await run("xcrun", "simctl", "install", self.udid, app, timeout=180)

    async def start(self):
        await run("xcrun", "simctl", "terminate", self.udid, self.app, check=False)
        with open(self.folder / "game.log", "ab") as log:
            self.console = await asyncio.create_subprocess_exec(
                "xcrun",
                "simctl",
                "launch",
                "--console-pty",
                self.udid,
                self.app,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
        self.pid = None
        for _ in range(40):
            await asyncio.sleep(0.25)
            if await self._find():
                return
        raise DeviceGone("Game không mở được trên máy giả lập, xem game.log")

    async def _find(self) -> int | None:
        for line in (
            (await run("xcrun", "simctl", "spawn", self.udid, "launchctl", "list", check=False))
            .decode("utf-8", "replace")
            .splitlines()
        ):
            if f"UIKitApplication:{self.app}[" in line and line.split()[0].isdigit():
                self.pid = int(line.split()[0])
                return self.pid
        return None

    async def alive(self) -> bool:
        if not self.pid:
            return False
        try:
            os.kill(self.pid, 0)  # a simulated app is a process of this Mac
            return True
        except OSError:
            return False

    async def front(self) -> bool:
        return (await self.ask(op="state", app=self.app))["state"] == 4

    async def look_how_held(self):
        answer = await self.ask(op="state", app=self.app, held=True)
        self.held = answer.get("orientation") or self.held

    async def shot(self, to: Path) -> Path:
        raw = to.with_suffix(".raw.jpg")
        await run("xcrun", "simctl", "io", self.udid, "screenshot", "--type=jpeg", raw, timeout=20)
        with Image.open(raw) as im:
            self.wide, self.pixels = im.width > im.height, im.size
            im.convert("RGB").resize(_fit(im.size, 1280)).save(to, "JPEG", quality=88)
        raw.unlink()
        self.last = to
        return to

    def _at(self, x, y) -> tuple[float, float]:
        w, h = self.points
        if not self.wide:
            return x * w, y * h
        return (y * w, (1 - x) * h) if self.held == 4 else ((1 - y) * w, x * h)

    async def touch(self, fingers):
        sent = [[{"t": p["t"], **dict(zip("xy", self._at(p["x"], p["y"])))} for p in f] for f in fingers]
        for n in range(6):
            try:
                return await self.ask(op="touch", fingers=sent, timeout=max(p["t"] for f in fingers for p in f) + 25)
            except DeviceGone as e:
                if "one gesture" not in str(e) or n == 5:
                    raise
                await asyncio.sleep(1)  # on a busy Mac the last one is not quite over

    async def home(self):
        await self.ask(op="home")

    async def back_to_game(self):
        await run("xcrun", "simctl", "launch", self.udid, self.app)

    async def alert(self) -> dict | None:
        return (await self.ask(op="alert"))["alert"]

    async def answer_alert(self, button: str):
        await self.ask(op="alert", press=button)

    async def stop(self):
        await run("xcrun", "simctl", "terminate", self.udid, self.app, check=False)
        if self.console and self.console.returncode is None:
            try:
                await asyncio.wait_for(self.console.wait(), 5)
            except asyncio.TimeoutError:
                self.console.terminate()

    def log(self) -> str:
        """What the game has written since the last time this was asked."""
        file = self.folder / "game.log"
        if not file.exists():
            return ""
        with open(file, "rb") as f:
            f.seek(self.log_at)
            new = f.read()
        self.log_at += len(new)
        return new.decode("utf-8", "replace")

    async def use(self) -> dict:
        """{memory MB, cpu %}"""
        out = (await run("ps", "-o", "rss=,%cpu=", "-p", self.pid or 0, check=False)).split()
        return {"memory": round(int(out[0]) / 1024), "cpu": float(out[1])} if len(out) == 2 else {}

    def crash(self, since: float) -> str:
        """The system's own report about the game's death."""
        for f in sorted(
            (Path.home() / "Library/Logs/DiagnosticReports").glob("*.ips"), key=lambda f: -f.stat().st_mtime
        )[:8]:
            if f.stat().st_mtime < since:
                break
            text = f.read_text("utf-8", "replace")
            if self.app in text[:4000]:
                body = text.split("\n", 1)[-1]
                try:
                    d = json.loads(body)
                    stack = next((t for t in d["threads"] if t.get("triggered")), d["threads"][0])["frames"][:12]
                    images = [i.get("name", "?") for i in d["usedImages"]]
                    own = {
                        n
                        for n, i in enumerate(d["usedImages"])
                        if ".app/" in i.get("path", "")
                        and "/Xcode" not in i.get("path", "")
                        and "/CoreSimulator/Volumes/" not in i.get("path", "")
                    }
                    return (
                        f"{d.get('exception', {}).get('type', '')} {d.get('termination', {}).get('indicator', '')}\n"
                        + "\n".join(
                            f"{images[s['imageIndex']]} {s.get('symbol', hex(s['imageOffset']))}{OWN if s['imageIndex'] in own else ''}"
                            for s in stack
                        )
                    )
                except (ValueError, KeyError, IndexError, TypeError):
                    return text[:1500]
        return ""

    async def film(self, to: Path):
        self.recorder = (
            await asyncio.create_subprocess_exec(
                "xcrun",
                "simctl",
                "io",
                self.udid,
                "recordVideo",
                "--codec",
                "h264",
                "--force",
                str(to),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            ),
            to,
        )
        try:
            await asyncio.wait_for(self._rolling(), 8)
        except asyncio.TimeoutError:
            pass

    async def _rolling(self):
        while line := await self.recorder[0].stderr.readline():
            if b"Recording started" in line:
                return

    async def cut(self) -> Path | None:
        if not self.recorder:
            return None
        (p, to), self.recorder = self.recorder, None
        if p.returncode is None:
            p.send_signal(2)
            try:
                await asyncio.wait_for(p.communicate(), 15)
            except asyncio.TimeoutError:
                p.kill()
                await p.wait()
        return to if to.exists() and to.stat().st_size else None

    async def close(self, rest=True):
        """`rest`: the phone stays on for a while, in case it is wanted again."""
        await self.cut()
        try:
            await self.stop()
        except DeviceGone:
            pass
        if not self.udid:
            return
        kept = {"hand": self.hand, "port": self.port, "token": self.token, "app": self.app}
        self.warm[self.udid] = kept
        if rest and self.hand and self.hand.returncode is None:
            kept["timer"] = asyncio.get_running_loop().create_task(Simulator._rest(self.udid))
        else:
            await Simulator.cool(self.udid)

    @staticmethod
    async def _rest(udid):
        await asyncio.sleep(REST)
        await Simulator.cool(udid)

    @staticmethod
    async def cool(udid=None):
        """Turns off one phone that was left on, or all of them. Each keeps a gigabyte of memory."""
        for u in [udid] if udid else list(Simulator.warm):
            kept = Simulator.warm.pop(u, None)
            if not kept:
                continue
            if (timer := kept.get("timer")) and timer is not asyncio.current_task():
                timer.cancel()
            hand = kept["hand"]
            await run(
                "xcrun", "simctl", "uninstall", u, kept["app"], check=False
            )  # the copy in there lies on the Mac's own disk
            if hand and hand.returncode is None:
                hand.terminate()
                try:
                    await asyncio.wait_for(hand.wait(), 12)
                except asyncio.TimeoutError:
                    hand.kill()
                    await hand.wait()
            await run("xcrun", "simctl", "shutdown", u, check=False, timeout=60)
            await asyncio.to_thread(sweep, u)
            tight = shutil.disk_usage(Path.home()).free < 15e9
            if await asyncio.to_thread(weight, u) > (LARGE / 3 if tight else LARGE):
                await run(
                    "xcrun", "simctl", "erase", u, check=False, timeout=90
                )  # iOS piles up caches in there; a blank phone takes a minute longer to open once


def _fit(size, longest):
    by = min(1, longest / max(size))
    return round(size[0] * by), round(size[1] * by)


# ---------------------------------------------------------------- Android


class Android(Handset):
    """A phone on a cable comes first, then our own simulated one. Nothing on a real phone is changed but the game under test."""

    platform = "android"

    def __init__(self, about: dict, folder: Path, serial=""):
        super().__init__(about, folder)
        self.serial, self.adb, self.pid, self.logger, self.changed = serial, bundle._tool("adb"), None, None, False

    @staticmethod
    def list() -> list[dict]:
        adb = bundle._tool("adb")
        if not adb:
            return []
        out = subprocess.run([adb, "devices", "-l"], capture_output=True, text=True, timeout=20).stdout
        return [
            {
                "serial": m[1],
                "state": m[2],
                "name": (re.search(r"model:(\S+)", m[3]) or [None, m[1]])[1].replace("_", " "),
            }
            for m in re.finditer(r"(?m)^(\S+)\s+(device|unauthorized|offline)\b(.*)$", out)
        ]

    @staticmethod
    def ready() -> str:
        if not bundle._tool("adb"):
            return "Máy chưa có adb. Cài Android Build Support trong Unity Hub hoặc Android Studio."
        found = Android.list()
        if any(d["state"] == "device" for d in found) or emulator.installed():
            return ""
        if any(d["state"] == "unauthorized" for d in found):
            return "Điện thoại đã cắm nhưng chưa cho phép. Mở điện thoại và bấm Cho phép gỡ lỗi USB."
        return (
            "Chưa có điện thoại Android. Cắm máy bằng dây và bật Gỡ lỗi USB, hoặc cài máy ảo bằng lệnh ./owl android."
        )

    async def sh(self, *command, timeout=30.0, check=True) -> str:
        return (await run(self.adb, "-s", self.serial, "shell", *command, timeout=timeout, check=check)).decode(
            "utf-8", "replace"
        )

    async def open(self, say=lambda t: None):
        if why := await asyncio.to_thread(self.ready):
            raise DeviceGone(why)
        found = [d for d in await asyncio.to_thread(self.list) if d["state"] == "device"]
        found = [d for d in found if self.serial in ("", d["serial"])]
        d = next((d for d in found if not d["serial"].startswith("emulator-")), None)
        if d is None and emulator.installed():
            say("Mở máy Android giả lập")
            for u in list(Simulator.warm):  # two simulated phones at once are too much for most Macs
                await Simulator.cool(u)
            if why := await emulator.boot():
                raise DeviceGone(why)
            d = {"serial": emulator.SERIAL, "name": "Android 15 giả lập"}
        d = d or found[0]
        self.serial, self.name = d["serial"], d["name"]
        self.simulated = self.serial.startswith("emulator-")
        say(f"Nối với {self.name}")
        await self.sh("input", "keyevent", "KEYCODE_WAKEUP", check=False)
        await self.sh("wm", "dismiss-keyguard", check=False)

    async def install(self, app: Path):
        if self.serial == emulator.SERIAL:  # each test on our own phone begins as a new player
            await run(self.adb, "-s", self.serial, "uninstall", self.app, check=False)
        try:
            await run(self.adb, "-s", self.serial, "install", "-r", "-t", "-g", app, timeout=300)
        except DeviceGone as e:
            if "UPDATE_INCOMPATIBLE" in str(e):
                raise DeviceGone(
                    "Trên máy đã có game này ký bằng khoá khác. Gỡ bản đó ra rồi thử lại (dữ liệu chơi của nó sẽ mất, nên app không tự gỡ)."
                )
            raise

    async def start(self):
        await self.sh("am", "force-stop", self.app)
        if self.logger and self.logger.returncode is None:
            self.logger.terminate()
        await run(self.adb, "-s", self.serial, "logcat", "-c", check=False)
        with open(self.folder / "game.log", "ab") as log:
            self.logger = await asyncio.create_subprocess_exec(
                self.adb,
                "-s",
                self.serial,
                "logcat",
                "-v",
                "brief",
                "Unity:V",
                "AndroidRuntime:E",
                "DEBUG:F",
                "libc:F",
                "ActivityManager:E",
                "*:S",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
        await self.sh("am", "start", "-W", "-n", f"{self.app}/{self.about['activity']}", timeout=60)
        if not await self._find():
            raise DeviceGone("Game mở lên rồi tắt ngay")

    async def _find(self) -> int | None:
        out = (await self.sh("pidof", self.app, check=False)).split()
        self.pid = int(out[0]) if out and out[0].isdigit() else None
        return self.pid

    async def alive(self) -> bool:
        before = self.pid
        return bool(await self._find()) and self.pid == before

    async def front(self) -> bool:
        return self.app in (await self.sh("dumpsys activity activities | grep -E 'ResumedActivity'", check=False))

    async def look_how_held(self):
        pass  # adb touches in the picture's own directions

    async def shot(self, to: Path) -> Path:
        raw = to.with_suffix(".png")
        raw.write_bytes(await run(self.adb, "-s", self.serial, "exec-out", "screencap", "-p", timeout=20))
        with Image.open(raw) as im:
            self.wide, self.pixels = im.width > im.height, im.size
            im.convert("RGB").resize(_fit(im.size, 1280)).save(to, "JPEG", quality=88)
        raw.unlink()
        self.last = to
        return to

    async def touch(self, fingers):
        """`input` starts anew for each press, so a rhythm is one script on the phone that waits between them."""
        w, h, script, now = *self.pixels, [], 0.0
        for f in fingers:
            a, b, took = f[0], f[-1], max(1, round((f[-1]["t"] - f[0]["t"]) * 1000))
            if a["t"] > now:
                script.append(f"sleep {a['t'] - now:.3f}")
            script.append(
                f"input swipe {a['x'] * w:.0f} {a['y'] * h:.0f} {b['x'] * w:.0f} {b['y'] * h:.0f} {took} &"
                if len(fingers) > 1
                else f"input swipe {a['x'] * w:.0f} {a['y'] * h:.0f} {b['x'] * w:.0f} {b['y'] * h:.0f} {took}"
            )
            now = a["t"]
        await self.sh(
            "; ".join([*script, *(["wait"] if len(fingers) > 1 else [])]).replace("&;", "&"), timeout=now + 30
        )

    async def push(self, a, b, seconds: float):
        w, h = self.pixels
        at = lambda k: f"{(a[0] + (b[0] - a[0]) * k) * w:.0f} {(a[1] + (b[1] - a[1]) * k) * h:.0f}"
        await self.sh(
            f"input motionevent DOWN {at(0)}; input motionevent MOVE {at(0.5)}; input motionevent MOVE {at(1)}; sleep {seconds:.1f}; input motionevent UP {at(1)}",
            timeout=seconds + 30,
        )

    async def home(self):
        await self.sh("input", "keyevent", "KEYCODE_HOME")

    async def back(self):
        await self.sh("input", "keyevent", "KEYCODE_BACK")

    async def back_to_game(self):
        await self.sh("am", "start", "-n", f"{self.app}/{self.about['activity']}")

    async def alert(self) -> dict | None:
        """The phone's own box over the game: it stopped, or it does not respond."""
        out = await self.sh("dumpsys window | grep -E 'mCurrentFocus'", check=False)
        m = re.search(r"(Application (?:Error|Not Responding)): ", out)
        return {"title": m[1], "buttons": []} if m else None

    async def answer_alert(self, button: str):
        await self.back()

    async def stop(self):
        await self.sh("am", "force-stop", self.app, check=False)

    log = Simulator.log

    async def use(self) -> dict:
        m = re.search(
            r"TOTAL(?: PSS)?:?\s+(\d+)", await self.sh("dumpsys", "meminfo", self.app, check=False, timeout=20)
        )
        return {"memory": round(int(m[1]) / 1024)} if m else {}

    def crash(self, since: float) -> str:
        file = self.folder / "game.log"
        lines = file.read_text("utf-8", "replace").splitlines() if file.exists() else []
        at = next(
            (
                i
                for i in range(len(lines) - 1, -1, -1)
                if "FATAL EXCEPTION" in lines[i] or "Fatal signal" in lines[i] or "ANR in" in lines[i]
            ),
            None,
        )
        if at is None:
            return ""
        if "Fatal signal" in lines[at]:  # what the processor held says nothing; the calls below it say where
            return "\n".join([lines[at], *[l for l in lines[at:] if re.search(r"Abort message|#\d\d +pc ", l)][:13]])
        return "\n".join(lines[at : at + 14])

    async def shape(self, kind: str | None):
        """The same phone with another screen: the game sees a small one, a tall one or a tablet. None: its own again."""
        self.changed = bool(kind)
        await self.sh("wm", "size", WIDTHS[kind] if kind else "reset")
        await asyncio.sleep(1.5)

    async def film(self, to: Path):
        p = await asyncio.create_subprocess_exec(
            self.adb,
            "-s",
            self.serial,
            "shell",
            "screenrecord",
            "--time-limit",
            "120",
            "/data/local/tmp/owl.mp4",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self.recorder = (p, to)
        await asyncio.sleep(0.6)

    async def cut(self) -> Path | None:
        if not self.recorder:
            return None
        (p, to), self.recorder = self.recorder, None
        await self.sh("pkill", "-INT", "screenrecord", check=False)
        try:
            await asyncio.wait_for(p.wait(), 10)
        except asyncio.TimeoutError:
            p.kill()
            await p.wait()
        await asyncio.sleep(0.3)
        await run(self.adb, "-s", self.serial, "pull", "/data/local/tmp/owl.mp4", to, check=False)
        await self.sh("rm", "-f", "/data/local/tmp/owl.mp4", check=False)
        return to if to.exists() and to.stat().st_size else None

    async def close(self, rest=True):
        if not self.serial:
            return
        try:
            await self.cut()
            if self.changed:
                await self.shape(None)
            await self.stop()
        except DeviceGone:
            pass
        if self.logger and self.logger.returncode is None:
            self.logger.terminate()
            await self.logger.wait()
        if self.serial == emulator.SERIAL:
            emulator.rest() if rest else await emulator.cool()


def ready(platform: str) -> str:
    return (Simulator if platform == "ios" else Android).ready()


def get(about: dict, folder: Path, shape="") -> Handset:
    return Simulator(about, folder, shape or "iphone") if about["platform"] == "ios" else Android(about, folder)
