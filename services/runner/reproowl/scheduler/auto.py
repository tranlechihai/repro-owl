"""
Testing by itself after the code changed. Off until a person turns it on for a game, and polite: it waits until the files have been left
alone for a while, the Editor is ready without compile errors, nothing else is queued, nobody is at the machine, and no Claude Code session
is working in the same project: it may need that Editor next.
"""

import asyncio
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from reproowl.core import profile as profiles
from reproowl.core.store import Store
from reproowl.targets import editors

LOOK, STABLE, IDLE, QUIET = (
    10,
    45,
    60,
    180,
)  # seconds: between looks, files left alone, hands off the machine, Claude Code silent
KINDS = (".cs", ".unity", ".prefab", ".asset", ".uxml", ".uss", ".shader", ".controller", ".anim", ".json", ".csv")
MINUTES = 4


def stamp(source: Path) -> dict[str, int]:
    """Every file that can change how the game behaves, with when it was last written. Works with any version control, or none."""
    found, todo = {}, [source / "Assets"]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for e in entries:
                    if e.name.startswith("."):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    elif e.name.endswith(KINDS):
                        found[str(Path(e.path).relative_to(source))] = e.stat().st_mtime_ns
        except OSError:
            continue
    return found


def changed(old: dict, new: dict) -> list[str]:
    return sorted(k for k in {**old, **new} if old.get(k) != new.get(k))


def idle() -> float:
    """Seconds since anyone touched keyboard or mouse. Where that cannot be told, the other conditions have to do."""
    if sys.platform != "darwin":
        return 999
    out = subprocess.run(
        ["ioreg", "-c", "IOHIDSystem", "-r", "-k", "HIDIdleTime", "-d", "1"], capture_output=True, text=True, timeout=10
    ).stdout
    times = [int(n) for n in re.findall(r'"HIDIdleTime" = (\d+)', out)]
    return min(times) / 1e9 if times else 999


def coder(source: Path, root: Path | None = None, but=()) -> float:
    """Seconds since a Claude Code session of this project last wrote something down. Only the time of the file is looked at.
    `but`: conversations that do not count."""
    folder = (root or Path.home() / ".claude/projects") / re.sub(r"[^A-Za-z0-9]", "-", str(source))
    try:
        return max(0.0, time.time() - max(f.stat().st_mtime for f in folder.glob("*.jsonl") if f.stem not in but))
    except (OSError, ValueError):
        return 999


def difference(source: Path, since: str, files: list[str], most=2500) -> str:
    """What changed inside the scripts, for the AI to aim by."""
    code = [f for f in files if f.endswith((".cs", ".uss", ".uxml"))][:30]
    if not code or not re.fullmatch(r"[0-9a-f]{7,40}", since or ""):
        return ""
    out = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(source), "diff", "-U1", "--no-color", since, "--", *code],
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout
    return "\n".join(l for l in out.splitlines() if not l.startswith(("index ", "diff --git", "--- ")))[:most]


class Auto:
    def __init__(self, store: Store, start, busy):
        self.store, self.start, self.busy = (
            store,
            start,
            busy,
        )  # start(project, changed, diff, minutes); busy(project) -> bool
        self.last: dict[str, tuple[dict, float]] = {}
        self.says: dict[str, str] = {}  # what it is waiting for, for the screen

    def turn(self, project: str, on: bool, minutes: float = MINUTES):
        self.store.pref(project, "auto", {"on": on, "minutes": minutes})
        self.store.pref(project, "auto_seen", None)  # what lies there now is the starting point
        self.last.pop(project, None)
        self.says.pop(project, None)

    def about(self, project: str) -> dict:
        return {
            "on": False,
            "minutes": MINUTES,
            **(self.store.pref(project, "auto") or {}),
            "says": self.says.get(project, ""),
        }

    async def watch(self):
        while True:
            for name in profiles.names():
                try:
                    if (self.store.pref(name, "auto") or {}).get("on"):
                        self.says[name] = await self.look(name)
                except Exception as e:
                    self.says[name] = f"{type(e).__name__}: {e}"[:200]
            await asyncio.sleep(LOOK)

    async def look(self, name: str) -> str:
        source = Path((profiles.load(name).data.get("source") or {}).get("path") or "/nonexistent")
        if not source.is_dir():
            return "Chưa biết thư mục project"
        now, seen = await asyncio.to_thread(stamp, source), self.store.pref(name, "auto_seen")
        if seen is None:
            commit, _ = await asyncio.to_thread(profiles.state_of, source)
            self.store.pref(name, "auto_seen", {"files": now, "commit": commit})
            return "Đang chờ code đổi"
        files = changed(seen["files"], now)
        if not files:
            return "Đang chờ code đổi"
        if self.last.get(name, ({}, 0))[0] != now:
            self.last[name] = (now, time.monotonic())
        waited = time.monotonic() - self.last[name][1]
        said = f"{len(files)} file đã đổi. "
        if waited < STABLE:
            return said + "Chờ sửa xong"
        editor = editors.Editor.open.get(name)
        if editor is None:
            return said + "Chờ mở Unity"
        if editor.errors:
            return said + "Chờ hết lỗi biên dịch"
        if editor.state != "ready" or editor.mine or self.busy(name):
            return said + "Chờ Unity rảnh"
        if await asyncio.to_thread(idle) < IDLE:
            return said + "Chờ bạn rời máy một phút"
        if await asyncio.to_thread(coder, source) < QUIET:
            return said + "Chờ Claude Code làm xong trong project này"
        diff = await asyncio.to_thread(difference, source, seen.get("commit") or "", files)
        commit, _ = await asyncio.to_thread(profiles.state_of, source)
        run = self.start(name, files, diff, (self.store.pref(name, "auto") or {}).get("minutes") or MINUTES)
        self.store.pref(name, "auto_seen", {"files": now, "commit": commit})
        return f"Đã bắt đầu {run}"
