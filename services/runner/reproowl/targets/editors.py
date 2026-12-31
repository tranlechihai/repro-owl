"""
Unity Editors that are open now. Each keeps one line to this service; a game played there talks through /player like any other.
The Editor side refuses when the developer is playing, and puts saves and settings back afterwards (packages/com.reproowl.unity/Editor).
"""

import asyncio
import json
import secrets
import time

from reproowl.play.player import PlayerLost, Session

COMMAND = "unity-editor"  # stands where a build has its executable


# Shapes that break layouts in different ways: notch, short with a home button, very tall, small and cheap, tablet.
TELLING = (
    "Apple iPhone 13 Pro",
    "Apple iPhone SE (2nd generation)",
    "Samsung Galaxy Z Flip3 5G",
    "Motorola Moto G7 Power",
    "Apple iPad (7th gen)",
)


def telling(devices: list[dict]) -> list[str]:
    """A few phones worth checking on, out of all the Editor knows."""
    names = [d["name"] for d in devices]
    return [n for n in TELLING if n in names] or names[:4]


class NotNow(PlayerLost):
    """The Editor is there but cannot play at this moment. Trying again at once would not help."""


def build_id(project: str) -> str:
    return f"{project}-editor"


class Editor:
    open: dict[str, "Editor"] = {}  # project id -> its Editor

    def __init__(self, socket, hello: dict):
        self.socket, self.about, self.devices = (
            socket,
            {k: hello.get(k) for k in ("path", "title", "unity", "pid", "portrait", "target", "new_input")},
            hello.get("devices") or [],
        )
        self.state, self.mine, self.errors, self.scene, self.heard = "ready", False, "", "", time.monotonic()
        self.asked: dict[str, asyncio.Queue] = {}
        self.changed = asyncio.Event()
        self.gone, self.can, self.since = False, hello.get("can") or [], time.time()

    def card(self) -> dict:
        return {
            **self.about,
            "state": self.state,
            "mine": self.mine,
            "errors": self.errors,
            "scene": self.scene,
            "devices": self.devices,
            "suggested": telling(self.devices),
        }

    async def say(self, type_: str, **body):
        await self.socket.send_text(json.dumps({"type": type_, **body}, ensure_ascii=False))

    async def ask(self, type_: str, quiet: float, on=None, **body) -> dict:
        """One request, its answer. `quiet`: how long the Editor may say nothing at all about it."""
        id_ = "e" + secrets.token_hex(4)
        line = self.asked[id_] = asyncio.Queue()
        try:
            await self.say(type_, id=id_, **body)
            while True:
                try:
                    m = await asyncio.wait_for(line.get(), quiet)
                except asyncio.TimeoutError:
                    raise NotNow("Unity Editor không trả lời. Có thể đang mở hộp thoại hoặc đang bận.")
                if m["type"] == "refused":
                    raise NotNow(m.get("why") or "Unity Editor từ chối")
                if m["type"] == "scan_progress":
                    on and on(m)
                    continue
                return m
        finally:
            self.asked.pop(id_, None)

    @classmethod
    async def serve(cls, socket, adopt):
        """The /editor endpoint. A browser cannot be an Editor: it always says where its page came from, and an Editor never does."""
        if socket.headers.get("origin"):
            await socket.close(4403)
            return
        await socket.accept()
        me, project = None, None
        try:
            hello = json.loads(await asyncio.wait_for(socket.receive_text(), 10))
            if hello.get("type") != "hello" or not isinstance(hello.get("path"), str):
                return
            me = cls(socket, hello)
            project = await asyncio.to_thread(adopt, hello)
            cls.open[project] = me
            await me.say("welcome", project=project)
            while True:
                m = json.loads(await socket.receive_text())
                me.heard = time.monotonic()
                if m.get("type") == "state":
                    me.state, me.mine, me.errors, me.scene = (
                        m.get("state", ""),
                        bool(m.get("mine")),
                        m.get("errors", ""),
                        m.get("scene", ""),
                    )
                    me.changed.set()
                elif m.get("id") in me.asked:
                    me.asked[m["id"]].put_nowait(m)
        except Exception:
            pass  # closed, reloading its code, or gone: it calls again by itself
        finally:
            if me is not None:
                me.gone = True
                me.changed.set()
                if cls.open.get(project) is me:
                    del cls.open[project]


async def ready(project: str, seconds: float) -> Editor:
    """The Editor of a project, able to play. It hangs up for a few seconds whenever it reloads code, so a short wait is normal."""
    end = time.monotonic() + seconds
    while True:
        e = Editor.open.get(project)
        if e and e.state == "ready" and not e.mine:
            return e
        if time.monotonic() > end:
            if e is None:
                raise NotNow("Unity Editor của game này chưa mở, hoặc chưa cài plugin ReproOwl")
            raise NotNow(
                "Bạn đang Play trong Editor. Dừng Play rồi thử lại."
                if e.state == "playing" and not e.mine
                else "Unity Editor đang bận" + (f": {e.errors[:200]}" if e.errors else "")
            )
        await asyncio.sleep(0.2)


class EditorSession(Session):
    """A game played inside the open Editor. No process of ours: closing means leaving Play mode."""

    async def launch(self, command, args, env, hello_timeout=90.0):
        editor = await ready(self.project, 45 if self.name.endswith("-1") else 90)
        Session.waiting[self.name] = self
        full = [
            *args,
            "--reproowl-url",
            self.url,
            "--reproowl-run",
            self.name,
            "--reproowl-build",
            self.build,
            "--reproowl-evidence",
            str(self.folder),
            "--reproowl-token",
            self.token,
        ]
        self.note("launch", command=["Unity Editor", *args])
        await editor.ask("play", 40, args=full)
        end = time.monotonic() + hello_timeout
        while not self.ready.is_set():
            now = Editor.open.get(self.project)
            if (
                now
                and now is not editor
                and now.state == "ready"
                and not now.mine
                and time.monotonic() > end - hello_timeout + 8
            ):
                raise PlayerLost("Editor không vào được Play")
            if time.monotonic() > end:
                raise PlayerLost("Game trong Editor không chào trong thời gian cho phép")
            try:
                await asyncio.wait_for(self.ready.wait(), 0.3)
            except asyncio.TimeoutError:
                pass

    async def close(self):
        self.closing = True
        Session.waiting.pop(self.name, None)
        try:
            if self.socket is not None:
                await self.send("stop", reason="done", quit=True)
        except Exception:
            pass
        end, asked = time.monotonic() + 40, False
        while time.monotonic() < end:
            e = Editor.open.get(self.project)
            if e and e.state == "ready" and not e.mine:
                break
            if e and not asked and time.monotonic() > end - 34:  # the game did not take the hint; the Editor can
                asked = True
                try:
                    await e.say("stop")
                except Exception:
                    pass
            await asyncio.sleep(0.2)
        self.journal.close()

    def check(self):
        try:
            super().check()
        except PlayerLost as e:
            raise PlayerLost("Play trong Editor đã dừng giữa chừng" if "Mất kết nối" in str(e) else str(e))
