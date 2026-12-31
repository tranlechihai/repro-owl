"""One launched Player and the conversation with it. Owns the process: whatever happens, the process is gone at the end."""

import asyncio
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from reproowl import PROTOCOL
from reproowl.core import contract

BEAT, LOST_AFTER = 2.0, 6.0


class PlayerLost(Exception):
    """The Player crashed, froze or hung up. `crashed` is only set when the process ended by itself."""

    def __init__(self, reason, crashed=False):
        super().__init__(reason)
        self.crashed = crashed


class Refused(Exception):
    pass


class Session:
    """Created by the runner before launch; the /player socket finds it by run name and proves itself with the token."""

    waiting: dict[str, "Session"] = {}

    def __init__(self, name: str, project: str, build: str, folder: Path, url: str):
        self.name, self.project, self.build, self.folder, self.url = name, project, build, folder, url
        self.token, self.id = secrets.token_urlsafe(24), "s" + secrets.token_hex(4)
        self.socket = self.process = None
        self.seq_out = self.seq_in = 0
        self.state, self.state_rev, self.hello = {}, -1, {}
        self.heard = time.monotonic()
        self.ready, self.changed = asyncio.Event(), asyncio.Event()
        self.answers: dict[str, dict] = {}
        self.logs, self.events, self.perf, self.gaps = [], [], [], 0
        self.closing = False
        self.lost: str | None = None
        self.actions = 0
        self.on_event = self.on_state = None  # who wants to hear of every event, of every state
        self.drop_next: set[str] = set()  # test hook: message types to lose once, as a bad network would
        self.journal = open(folder / "events.jsonl", "a", encoding="utf-8")

    # ---------------------------------------------------------------- process

    async def launch(self, command: list[str], args: list[str], env: dict, hello_timeout=90.0):
        Session.waiting[self.name] = self
        full = [
            *command,
            *args,
            "--reproowl-url",
            self.url,
            "--reproowl-run",
            self.name,
            "--reproowl-build",
            self.build,
            "--reproowl-evidence",
            str(self.folder),
        ]
        self.note("launch", command=[Path(command[0]).name, *args])
        with open(self.folder / "player.out", "ab") as out:
            self.process = await asyncio.create_subprocess_exec(
                *full,
                stdout=out,
                stderr=out,
                stdin=asyncio.subprocess.DEVNULL,
                env={**os.environ, **env, "REPROOWL_TOKEN": self.token},
            )
        ready, ended = asyncio.create_task(self.ready.wait()), asyncio.create_task(self.process.wait())
        done, _ = await asyncio.wait({ready, ended}, timeout=hello_timeout, return_when=asyncio.FIRST_COMPLETED)
        for task in (ready, ended):
            if task not in done:
                task.cancel()
        if ready not in done:
            raise PlayerLost(
                f"Player thoát ngay khi mở (mã {self.process.returncode})"
                if ended in done
                else "Player không chào trong thời gian cho phép",
                crashed=ended in done,
            )

    async def close(self):
        self.closing = True
        Session.waiting.pop(self.name, None)
        try:
            if self.socket is not None:
                await self.send("stop", reason="done", quit=True)
        except Exception:
            pass  # already gone; the process is dealt with below
        if self.process is not None and self.process.returncode is None:
            try:
                await asyncio.wait_for(self.process.wait(), 8)
            except asyncio.TimeoutError:
                self.process.terminate()
                try:
                    await asyncio.wait_for(self.process.wait(), 5)
                except asyncio.TimeoutError:
                    self.process.kill()
                    await self.process.wait()
        self.journal.close()

    def check(self):
        if self.process is not None and self.process.returncode is not None:
            raise PlayerLost(f"Player tự thoát (mã {self.process.returncode})", crashed=True)
        if self.lost:
            raise PlayerLost(self.lost)
        if time.monotonic() - self.heard > LOST_AFTER:
            raise PlayerLost("Mất 3 nhịp heartbeat")

    # ---------------------------------------------------------------- socket

    def note(self, kind: str, **data):
        if not self.journal.closed:
            self.journal.write(
                json.dumps({"at": round(time.time(), 3), "kind": kind, **data}, ensure_ascii=False, default=str) + "\n"
            )
            self.journal.flush()

    async def send(self, type_: str, **body):
        self.seq_out += 1
        message = {"v": PROTOCOL, "run": self.name, "session": self.id, "seq": self.seq_out, "type": type_, **body}
        await self.socket.send_text(json.dumps(message, ensure_ascii=False))
        return message

    @classmethod
    async def serve(cls, socket):
        """The /player endpoint: greet, check, then listen until it hangs up."""
        await socket.accept()
        session = None
        try:
            hello = json.loads(await asyncio.wait_for(socket.receive_text(), 10))
            session = cls.waiting.get(hello.get("run", "")) if isinstance(hello, dict) else None
            why = contract.problem(hello)
            if (
                session is None
                or session.socket is not None
                or why
                or hello["type"] != "hello"
                or not hmac.compare_digest(hello["token"], session.token)
            ):
                session = None
                await socket.close(4401)
                return
            if (hello["project"], hello["build"]) != (session.project, session.build):
                session.lost = f"Sai bản: Player là {hello['project']}/{hello['build']}"
                session.ready.set()
                await socket.close(4409)
                return
            session.socket, session.seq_in, session.heard = socket, hello["seq"], time.monotonic()
            session.hello = {k: v for k, v in hello.items() if k != "token"}
            session.note("hello", **{k: v for k, v in session.hello.items() if k not in ("v", "run", "seq", "type")})
            await session.send("ready")
            beat = asyncio.create_task(session._beat())
            try:
                while True:
                    session._take(json.loads(await socket.receive_text()))
                    if session.gaps_pending:
                        session.gaps_pending = False
                        await session.send("observe")
            finally:
                beat.cancel()
        except Exception as e:  # any end of the conversation is the same to the runner: the Player is gone
            if session is not None and not session.closing and session.lost is None:
                session.lost = f"Mất kết nối với Player ({type(e).__name__})"
        finally:
            if session is not None:
                session.changed.set()

    gaps_pending = False

    async def _beat(self):
        while True:
            await asyncio.sleep(BEAT)
            await self.send("heartbeat")

    def _take(self, m):
        why = contract.problem(m)
        if why or m.get("session") != self.id:
            self.note("bad_message", problem=why or "wrong session")
            return
        self.heard = time.monotonic()
        if m["seq"] != self.seq_in + 1:
            self.gaps += 1
            self.gaps_pending = True
        self.seq_in = m["seq"]
        kind = m["type"]
        body = {k: v for k, v in m.items() if k not in ("v", "run", "session", "seq", "type")}
        if kind == "state":
            if m["state_rev"] != self.state_rev:
                self.note(
                    "state",
                    rev=m["state_rev"],
                    frame=m["frame_id"],
                    ms=m["mono_ms"],
                    scene=m["state"].get("scene"),
                    facts=m["state"].get("facts"),
                )
            self.state, self.state_rev = m["state"], m["state_rev"]
            self.ready.set()
            self.on_state and self.on_state()
        elif kind in ("ack", "result"):
            if kind in self.drop_next:
                self.drop_next.discard(kind)
                self.note("dropped_for_test", type=kind, id=m["id"])
                return
            self.answers.setdefault(m["id"], {})[kind] = body
            self.note(kind, **body)
        elif kind == "log":
            self.logs.append(body)
            self.note("log", **body)
        elif kind == "event":
            self.events.append(body)
            self.on_event and self.on_event(body)
            self.note("event", **body)
        elif kind == "perf":
            self.perf.append(body)
            self.note("perf", **body)
        self.changed.set()

    async def next_change(self, timeout: float):
        self.changed.clear()
        self.check()
        try:
            await asyncio.wait_for(self.changed.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        self.check()

    async def act(self, op: str, timeout: float = 5.0, strict: bool = False, **body) -> dict:
        """Sends one action and waits for its result. A lost answer is asked for again under the same ID, so it runs once."""
        self.actions += 1
        id_ = f"a{self.actions:03d}"
        message = {
            "id": id_,
            "op": op,
            "timeout_ms": int(timeout * 1000),
            **{k: v for k, v in body.items() if v is not None},
        }
        if strict:
            message["state_rev"] = self.state_rev
        self.note("act", **message)
        if body.get("xy") and op != "capture":
            self.pointed = (time.monotonic(), body["xy"])
        await self.send("act", **message)
        deadline, ask, late = time.monotonic() + timeout + 5, time.monotonic() + 1.5, time.monotonic() + timeout + 1
        while time.monotonic() < deadline:
            got = self.answers.get(id_, {})
            if got.get("ack", {}).get("accepted") is False:
                raise Refused(got["ack"].get("reason", "refused"))
            if "result" in got:
                # What the action changed arrives just after its result. Nobody should judge the state before it.
                settle = time.monotonic() + 1
                while self.state_rev < got["result"]["state_rev"] and time.monotonic() < settle:
                    await self.next_change(0.1)
                return got["result"]
            if time.monotonic() > (late if "ack" in got else ask):
                ask = late = time.monotonic() + 1.5
                self.note("ask_again", id=id_)
                await self.send("act", **message)
            await self.next_change(0.25)
        raise PlayerLost(f"Không nhận được kết quả của {id_} ({op})")

    @property
    def facts(self) -> dict:
        return {**self.state.get("facts", {}), "scene": self.state.get("scene")}
