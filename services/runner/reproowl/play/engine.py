"""Plays one case once: steps in, observations out. Being unable to go on is BLOCKED; only a rule seen broken is FAIL."""

import asyncio
import hashlib
import json
import random
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from reproowl import paths
from reproowl.brain import ai
from reproowl.core import verdict
from reproowl.core.clock import Clock
from reproowl.core.facts import judge
from reproowl.core.profile import Case, Profile
from reproowl.play.helm import Helm
from reproowl.play.pilot import EYEING, STEER, WAYS, Pilot, Stuck
from reproowl.play.player import PlayerLost, Refused, Session
from reproowl.play.tester import Tester, ours
from reproowl.targets.editors import COMMAND, EditorSession, NotNow


@dataclass
class Outcome:
    verdict: str = verdict.BLOCKED
    reason: str = ""
    checks: list = field(default_factory=list)
    crashed: bool = False
    lost: bool = False
    refused: bool = False  # could not even begin, and trying again at once would not help
    findings: list = field(default_factory=list)
    data: dict = field(default_factory=dict)


class Play(Tester, Pilot, Helm):
    def __init__(
        self,
        profile: Profile,
        case: Case,
        build: dict,
        folder: Path,
        url: str,
        tag: str,
        memory: dict,
        seed: int = 1,
        mind=None,
        on_step=None,
        store=None,
        clock=None,
        freeze="auto",
    ):
        self.profile, self.case, self.build, self.folder, self.url, self.tag = profile, case, build, folder, url, tag
        self.memory = memory  # case id -> slot -> facts; shared by the run so variants can be judged against controls
        self.mine = memory.setdefault(case.id, {})
        self.mine.clear()
        self.random, self.seed, self.mind, self.on_step, self.store = (
            random.Random(seed),
            seed,
            mind,
            on_step or (lambda text: None),
            store,
        )
        self.session: Session | None = None
        self.launches = 0
        self.out = Outcome()
        self.replay = []
        self.sessions = []
        self.keys = {"use": "E", "back": "Escape", **(profile.data.get("keys") or {})}
        self.thoughts, self.played, self.path, self.vocabulary, self.drafted, self.looks = [], [], [], {}, [], 0
        self.whole, self.summary = [], None  # every press since the game was opened
        self.clock, self.freeze = clock or Clock(), freeze
        self._begin_helm()
        self.rechecking = None  # what the second camera sees again, while one problem is looked at once more
        self.testing = False
        self.trail, self.own, self.reel = None, False, None  # while a problem is played again to be counted
        self.pushes = 0  # how often holding a stick did move the picture
        self.strips = {}  # name -> [{file, frame, ms}], ms 0 is the moment itself
        self.fresh = []  # flashes seen and not yet written down
        self.window = next(
            (b["recipe"].get("size") for s in case.steps for k, b in s.items() if k == "recheck"), None
        )  # the shape of screen to open the game in

    # ---------------------------------------------------------------- life of an attempt

    async def run(self) -> Outcome:
        self.folder.mkdir(parents=True, exist_ok=True)
        n = 0
        try:
            await self._launch()
            missing = [c for c in self.case.needs if c not in self.session.hello.get("capabilities", [])]
            if missing:
                raise Stuck("Build thiếu khả năng: " + ", ".join(missing))
            for n, step in enumerate(self.case.steps, 1):
                kind, body = next(iter(step.items()))
                self.on_step(f"{self.case.id} · bước {n}/{len(self.case.steps)} · {self._say(kind, body)}")
                self.session.note("step", n=n, step=step)
                began = time.monotonic()
                await getattr(self, "_" + kind)(n, body if isinstance(body, dict) else {"_": body})
                self.replay.append(
                    {
                        "step": n,
                        "do": step,
                        "seconds": round(time.monotonic() - began, 2),
                        "state_rev": self.session.state_rev,
                    }
                )
                if any(c["verdict"] == verdict.FAIL for c in self.out.checks):
                    break
        except Stuck as e:
            self.out.reason = f"Bước {n}: {e}"
        except PlayerLost as e:
            await self._died(e)
            self.out.reason, self.out.crashed, self.out.lost, self.out.refused = (
                str(e) if n == 0 else f"Bước {n}: {e}",
                e.crashed,
                True,
                isinstance(e, NotNow),
            )
            if e.crashed and n > 0 and not self.testing:
                self._record(n, "SYS-R01", False, {"process": "không tự thoát"}, {"process": str(e)}, None)
        else:
            self.out.reason = ""
        finally:
            await self._end(n)
        return self.out

    async def _died(self, e: PlayerLost) -> bool:
        """A crash cuts the line a moment before the process is seen to be gone. Asked in one place, so a crash is a crash wherever it is met."""
        if not e.crashed and str(e).startswith("Mất kết nối") and self.session.process is not None:
            try:
                code = await asyncio.wait_for(self.session.process.wait(), 3)
                if code != 0:
                    e.crashed, e.args = True, (f"Player tự thoát (mã {code})",)
            except asyncio.TimeoutError:
                pass
        return e.crashed

    async def _end(self, n):
        """Closing up is not part of the case's time: once the steps are over, a late bell must not lose what they showed."""
        closing = asyncio.ensure_future(self._finish(n))
        while not closing.done():
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError:
                if closing.cancelled():
                    raise

    async def _launch(self):
        self.launches += 1
        name = f"{self.tag}-{self.launches}"
        self.session = (EditorSession if self.build["command"][0] == COMMAND else Session)(
            name, self.profile.id, self.build["id"], self.folder, self.url
        )
        self.sessions.append(self.session)
        self.session.on_event, self.session.on_state = self._happened, self._saw
        reshaped = self.window and not any(
            "recheck" in s for s in self.case.steps
        )  # the same way walked again: as new as the first time
        if reshaped:
            (self.folder / "save-shape.json").unlink(missing_ok=True)
        fill = {"save": str(self.folder / ("save-shape.json" if reshaped else "save.json")), "folder": str(self.folder)}
        launch = self.profile.data.get("launch") or {}
        editor, goes_on, begins = (
            isinstance(self.session, EditorSession),
            not reshaped and (self.launches > 1 or self._goes_on()),
            self.folder / f"start-{self.launches}",
        )
        kept = self._start_of_the_way() if self.launches == 1 else None
        if not editor and kept and (kept / "save.json").is_file():
            shutil.copy(kept / "save.json", fill["save"])
        elif not editor and goes_on and Path(fill["save"]).is_file():
            begins.mkdir(exist_ok=True)
            shutil.copy(fill["save"], begins / "save.json")
        args = (
            [a.format(**fill) for a in launch.get("args") or []]
            + self.build["args"]
            + ["--reproowl-project", self.profile.id]
        )
        if self.profile.data.get("watch"):
            args += ["--reproowl-watch", ";".join(f"{k}={v}" for k, v in self.profile.data["watch"].items())]
        if (
            launch.get("fresh") and not kept and (self.launches == 1 and not self._goes_on() or reshaped)
        ):  # later launches of the same attempt are the player coming back
            args += ["--reproowl-fresh", "1"]
        if self.build["fault"]:
            args += ["--reproowl-fault", self.build["fault"]]
        if self.window:
            for name, size in (
                ("-screen-width", self.window[0]),
                ("-screen-height", self.window[1]),
                ("-screen-fullscreen", 0),
            ):
                if name in args:
                    args[args.index(name) + 1] = str(size)
                else:
                    args += [name, str(size)]
        if self.case.frame_watch or self.case.id in ("AI-TEST", "AI-WATCH", "AI-RECHECK"):
            args += ["--reproowl-frame-watch", "1"]
        if editor:
            args += (
                (["--reproowl-from", str(kept)] if kept else [])
                + (["--reproowl-keep", str(begins)] if goes_on else [])
                + ["--reproowl-slot", self._slot()]
            )
            args += (
                (["--reproowl-again"] if self.launches > 1 or self._goes_on() else [])
                + (["--reproowl-person"] if "watch" in (k for s in self.case.steps for k in s) else [])
                + ["--reproowl-profile"]
                + (["--reproowl-first-scene"] if launch.get("first_scene", True) else [])
                + (["--reproowl-device", self.case.device] if self.case.device else [])
            )
        self.whole, self.strokes = [], []
        await self.session.launch(self.build["command"], args, launch.get("env") or {}, launch.get("hello_seconds", 90))
        if goes_on:  # the way to a problem found from here does not begin at a new game
            self.whole.append(
                {
                    "start": {
                        "save": str(begins.relative_to(paths.evidence()))
                        if begins.is_dir() and any(begins.iterdir())
                        else ""
                    }
                }
            )
        self.session.check()

    def _slot(self) -> str:
        """Whose progress this is. A problem played again must not wipe what the long journey has reached."""
        return (
            "journey"
            if any((s.get("auto") or {}).get("journey") for s in self.case.steps)
            else "again"
            if self.case.id == "AI-RECHECK"
            else "played"
        )

    def _start_of_the_way(self) -> Path | None:
        """The save a problem was met on, when it was not met in a new game."""
        way = next((b["recipe"].get("path") or [] for s in self.case.steps for k, b in s.items() if k == "recheck"), [])
        name = way[0]["start"].get("save") if way and "start" in way[0] else None
        return folder if name and (folder := paths.evidence() / name).is_dir() else None

    def _goes_on(self) -> bool:
        """A long game: this run begins where the last one stopped."""
        return any((s.get("auto") or {}).get("resume") for s in self.case.steps)

    async def _finish(self, n):
        s = self.session
        try:
            if s and s.socket is not None and not self.out.lost and self.out.reason:
                await self._photo("stuck")
        except (PlayerLost, Refused, RuntimeError):
            pass
        for s in self.sessions:
            await s.close()
        exceptions = [l for s in self.sessions for l in s.logs if l["level"] == "exception" and not ours(l)]
        if exceptions and not self.testing:
            self._record(
                n,
                "SYS-R02",
                False,
                {"exceptions": 0},
                {"exceptions": len(exceptions), "first": exceptions[0]["message"][:300]},
                None,
            )
        suspects = [e["data"] for s in self.sessions for e in s.events if e["name"] == "frame_suspect"]
        if suspects and self.case.frame_watch:
            self._record(
                n,
                "SYS-R03",
                False,
                {"frame_suspects": 0},
                {"frame_suspects": len(suspects), "first": suspects[0]["files"]},
                suspects[0]["files"][1],
            )
        perf = [p for s in self.sessions for p in s.perf]
        if self.case.frame_watch and not suspects:
            seen = (perf[-1].get("capture") if perf else None) or {}
            share = round(seen.get("received", 0) / max(1, seen.get("rendered", 0)), 3)
            # Too many frames missed proves nothing, so that is "not tested", not "clean".
            self._record(
                n,
                "SYS-R06",
                True if share >= 0.9 else None,
                {"theo dõi": ">= 90% số frame", "nghi ngờ": 0},
                {"theo dõi": share, "nghi ngờ": 0, "frame": seen},
                None,
            )
        self.out.data = {
            "ai": {
                "model": self.mind.provider.name,
                "thoughts": len(self.thoughts),
                "played": self.played,
                "path": self.path if self.played and self.played[-1]["reached"] else [],
                "drafts": self.drafted,
                "looks": self.looks,
            }
            if self.mind and self.mind.provider and (self.played or self.looks)
            else None,
            "summary": self.summary,
            "missions": getattr(self, "told", []),
            "screens": getattr(self, "swept", []),
            "around": getattr(self, "around", []),
            "levels": [
                {k: v for k, v in lv.items() if k not in ("path", "again", "tries")}
                for lv in getattr(self, "levels", {}).values()
            ],
            "eyes": getattr(self, "eyes", None),
            "unlooked": getattr(self, "unlooked", 0),
            "again": self.mine.get("recheck"),
            "shots": getattr(self, "shots_taken", 0),
            "mishaps": getattr(self, "mishaps", []),
            "facts": s.facts if s else {},
            "state_rev": s.state_rev if s else -1,
            "launches": self.launches,
            "actions": sum(s.actions for s in self.sessions),
            "seq_gaps": sum(s.gaps for s in self.sessions),
            "errors_logged": sum(1 for s in self.sessions for l in s.logs if l["level"] == "error"),
            "seed": self.seed,
            "hello": s.hello if s else {},
            "perf": {
                "p50": round(sum(p["p50"] for p in perf) / len(perf), 2),
                "p95": round(max(p["p95"] for p in perf), 2),
                "p99": round(max(p["p99"] for p in perf), 2),
                "max": round(max(p["max"] for p in perf), 2),
                **{
                    k: round(sum(p.get(k) or 0 for p in perf) / len(perf), 1)
                    for k in (
                        "game_p50",
                        "game_p95",
                        "draw_calls",
                        "batches",
                        "set_pass",
                        "triangles",
                        "gc_bytes",
                        "texture_bytes",
                    )
                    if any(p.get(k) for p in perf)
                },
                "slow_total": sum(p.get("slow_total") or 0 for p in perf),
                "memory_mb": [round(perf[0]["memory_mb"]), round(perf[-1]["memory_mb"])],
                "capture": perf[-1].get("capture"),
            }
            if perf
            else None,
        }
        self.out.verdict = verdict.of_case([c["verdict"] for c in self.out.checks], blocked=bool(self.out.reason))
        (self.folder / "replay.json").write_text(
            json.dumps(
                {
                    "v": 1,
                    "project": self.profile.id,
                    "profile_rev": self.profile.rev,
                    "case": self.case.id,
                    "build": self.build["id"],
                    "fault": self.build["fault"],
                    "seed": self.seed,
                    "start": "save trống, mở game từ menu",
                    "steps": self.case.steps,
                    "played": self.replay,
                    "verdict": self.out.verdict,
                    "rules": sorted({c["rule"] for c in self.out.checks}),
                },
                ensure_ascii=False,
                indent=1,
            ),
            "utf-8",
        )

    @staticmethod
    def _say(kind, body):
        if isinstance(body, dict):
            return f"{kind} {body.get('goal') or body.get('ui') or body.get('object') or body.get('rule') or body.get('key') or ''}".strip()
        return f"{kind} {body or ''}".strip()

    # ---------------------------------------------------------------- looking

    def _facts(self):
        return self.session.facts

    async def _until(self, lines, seconds) -> bool:
        end = time.monotonic() + seconds
        while True:
            if judge(lines, self._facts(), self.mine)[0] is True:
                return True
            left = end - time.monotonic()
            if left <= 0:
                return False
            await self.session.next_change(min(0.5, left))

    def _ui(self, body) -> dict | None:
        """The button the player could press now: by its name, or by the words on it."""
        for item in self.session.state.get("ui", []):
            if item["covered"] or not item["interactable"]:
                continue
            if (
                "ui" in body
                and item["id"] == body["ui"]
                or "text" in body
                and re.search(body["text"], item["text"] or "")
            ):
                return item
        return None

    async def _find(self, body, seconds):
        end = time.monotonic() + seconds
        while True:
            if "object" in body:
                item = next(
                    (o for o in self.session.state.get("objects", []) if o["id"] == body["object"] and o["in_view"]),
                    None,
                )
            else:
                item = self._ui(body)
            if item:
                return item
            if time.monotonic() > end:
                raise Stuck("không thấy " + str(body.get("ui") or body.get("text") or body.get("object")))
            await self.session.next_change(0.3)

    async def _steady(self, item: dict, body: dict) -> dict:
        """A menu sliding in is not pressed until it stands still: the finger would land on its neighbour."""
        for _ in range(12):
            await self.session.send("observe")
            await self.session.next_change(0.3)
            await asyncio.sleep(0.08)
            now = self._ui(body)
            if now is None:
                return item
            if abs(now["xy"][0] - item["xy"][0]) + abs(now["xy"][1] - item["xy"][1]) < 0.004:
                return now
            item = now
        return item

    async def _photo(self, name) -> str | None:
        if "capture" not in self.session.hello.get("capabilities", []):
            return None
        name = re.sub(r"[^a-z0-9_-]", "-", str(name).lower())[:64]
        try:
            result = await self.session.act("capture", 5, name=name)
        except Refused:
            return None
        return result["hit"][5:] if result.get("status") == "handled" else None

    # ---------------------------------------------------------------- steps

    async def _wait(self, n, body):
        if not await self._until(body["when"], body.get("timeout", 20)):
            _, seen = judge(body["when"], self._facts(), self.mine)
            raise Stuck(
                f"chờ quá {body.get('timeout', 20)}s: {'; '.join(body['when'])} (đang thấy {json.dumps(seen, ensure_ascii=False)})"
            )

    async def _pause(self, n, body):
        """Only for what has no event to wait on (an animation settling)."""
        await asyncio.sleep(float(body["_"]))
        self.session.check()

    async def _press(self, op, body, extra=None):
        until, tries = body.get("until"), body.get("tries", 3 if body.get("until") else 1)
        for _ in range(tries):
            item = await self._find(body, body.get("timeout", 10))
            if "object" not in body:
                item = await self._steady(item, body)
            try:
                result = await self.session.act(
                    op, body.get("ms", 0) / 1000 + 4, xy=item["xy"], target_hint=item["id"], **(extra or {})
                )
            except Refused as e:
                raise Stuck(f"Player từ chối {op}: {e}")
            if result["status"] not in ("handled", "no_effect"):
                raise Stuck(f"{op} kết thúc với {result['status']} {result.get('note', '')}")
            hit = result.get("hit") or ""
            aimed = item["id"].split("#")[0]
            if not until:
                if aimed not in hit:
                    raise Stuck(f"định bấm {item['id']} nhưng trúng {hit or 'khoảng trống'}")
                return
            if await self._until(until, body.get("within", 3)):
                return
        raise Stuck(
            f"bấm {body.get('ui') or body.get('text') or body.get('object')} {tries} lần không tới {'; '.join(until)}"
        )

    async def _tap(self, n, body):
        if "at" in body:  # a bare place on the screen, for "tap anywhere"
            await self.session.act("tap", 5, xy=body["at"])
            return
        await self._press("tap", body)

    async def _hold(self, n, body):
        await self._press("hold", body, {"ms": body.get("ms", 900)})

    async def _drag(self, n, body):
        await self.session.act("drag", 6, xy=body["from"], to=body["to"], ms=body.get("ms", 400))

    async def _key(self, n, body):
        key, until = body.get("key") or body.get("_"), body.get("until")
        for _ in range(body.get("tries", 3 if until else 1)):
            try:
                await self.session.act("key", 5, key=key, ms=body.get("ms", 80))
            except Refused as e:
                raise Stuck(f"Player từ chối phím {key}: {e}")
            if not until or await self._until(until, body.get("within", 3)):
                return
        raise Stuck(f"nhấn {key} không tới {'; '.join(until)}")

    async def _walk_to(self, n, body):
        await self._ready_to_walk()
        await self._move("walk_to", body, body.get("timeout", 25), distance=body.get("distance", 1.6))

    async def _look_at(self, n, body):
        await self._ready_to_walk()
        await self._move("look_at", body, body.get("timeout", 8))

    async def _move(self, op, body, timeout, **more):
        try:
            result = await self.session.act(op, timeout, object=body.get("object"), point=body.get("point"), **more)
        except Refused as e:
            raise Stuck(f"Player từ chối {op}: {e}")
        if result["status"] != "handled":
            raise Stuck(f"{op} {body.get('object') or body.get('point')}: {result['status']} {result.get('note', '')}")

    async def _remember(self, n, body):
        facts = self._facts()
        self.mine[body["as"]] = {k: facts[k] for k in body["facts"] if k in facts} if "facts" in body else dict(facts)

    async def _shot(self, n, body):
        await self._photo(f"{n:02d}-{body['_']}")

    async def _relaunch(self, n, body):
        """Closes the game as a player would and opens it again on the same save."""
        await self.session.close()
        await self._launch()

    async def _check(self, n, body):
        ok = await self._until(body["expect"], body.get("within", 3))
        if ok and body.get("stays"):
            end = time.monotonic() + body["stays"]
            while ok and time.monotonic() < end:
                await self.session.next_change(0.25)
                ok = judge(body["expect"], self._facts(), self.mine)[0] is not False
        final, seen = judge(body["expect"], self._facts(), self.mine)
        shot = await self._photo(f"{n:02d}-{body['rule']}")
        self._record(
            n, body["rule"], True if ok else final if final is not True else False, {"all": body["expect"]}, seen, shot
        )

    async def _compare(self, n, body):
        """This case's facts against a control's, kept under the same name earlier in this run."""
        control = self.memory.get(body["with"], {}).get(body["at"])
        mine = self.mine.get(body["at"], {})
        if control is None:
            self._record(
                n,
                body["rule"],
                None,
                {"with": body["with"]},
                {"note": "chưa có lượt đối chứng hợp lệ trong phiên này"},
                None,
            )
            return
        want = {f: control.get(f) for f in body["facts"]}
        got = {f: mine.get(f) for f in body["facts"]}
        unknown = [f for f in body["facts"] if f not in control or f not in mine]
        self._record(n, body["rule"], None if unknown else want == got, want, got, None)

    def _record(self, n, rule, ok, expected, observed, shot):
        r = self.profile.rules.get(rule) or SYSTEM_RULES[rule]
        self.out.checks.append(
            {
                "step": n,
                "rule": rule,
                "rule_rev": r.get("rev", 1),
                "verdict": verdict.of_check(ok, r.get("approval", "draft")),
                "expected": expected,
                "observed": observed,
                "shot": shot,
                "scene": self._facts().get("scene") if self.session else "",
            }
        )

    # ---------------------------------------------------------------- looking around on its own

    def _place(self) -> str:
        facts = self._facts()
        keep = self._marks()
        if not self.profile.data.get("state_key"):  # nobody said what makes a place, so: what can be pressed there
            facts = {
                **facts,
                "pressable": sorted(
                    re.sub(r"#\d+$", "", i["id"]) for i in self.session.state.get("ui", []) if i.get("interactable")
                )
                + sorted(
                    {
                        re.sub(r"(\(Clone\)|[\s_]*\(?\d+\)?|#\d+)+$", "", o["id"])
                        for o in self.session.state.get("objects", [])
                        if o.get("interactable") or o.get("reachable")
                    }
                ),
            }  # a board with one tile less is the same place
            keep = [*keep, "pressable"]
        return hashlib.sha256(
            json.dumps([facts.get("scene"), {k: facts.get(k) for k in keep}], sort_keys=True, default=str).encode()
        ).hexdigest()[:12]

    def _marks(self) -> list:
        """The facts that make a place: named by the profile, or else the watched ones that are words or yes/no."""
        return self.profile.data.get("state_key") or [
            k
            for k in ("paused", *(self.profile.data.get("watch") or {}))
            if isinstance(self._facts().get(k), (str, bool))
        ]

    def _stands(self) -> list:
        return (self.session.state.get("player") or {}).get("pos") or [0, 0, 0]

    def _legal(self, avoid, more=False) -> dict:
        """What a player could do right now: name -> (how, target, in words)."""
        state, moves, hold = self.session.state, {}, self.profile.data.get("hold_text")
        ready = self._facts().get("input_ready", self.testing and self._walks())
        for item in state.get("ui", []):
            if (
                item["interactable"]
                and not item["covered"]
                and not any(re.search(a, f"{item['id']} {item['text']}") for a in avoid)
            ):
                how = "hold" if hold and re.search(hold, item["text"] or "") else "tap"
                moves["press " + item["id"]] = (
                    how,
                    {"ui": item["id"]},
                    f"{'press and hold' if how == 'hold' else 'press'} button {item['id']}"
                    + (f' "{item["text"][:60]}"' if item["text"] else ""),
                )
        for o in state.get("objects", []):
            if any(re.search(a, o["id"]) for a in avoid):
                continue
            if o.get("in_view") and o.get("xy") and STEER.search(o["id"]):
                (x, y), turns = o["xy"], bool(EYEING.search(o["id"])) and not re.search("(?i)stick|d.?pad", o["id"])
                for way, (dx, dy) in WAYS.items():
                    if turns and dy:
                        continue
                    to = [
                        round(min(0.98, max(0.02, x + dx * (0.25 if turns else 0.12))), 4),
                        round(min(0.98, max(0.02, y + dy * 0.2)), 4),
                    ]
                    moves[f"push {o['id']} {way}"] = (
                        "steer",
                        {"xy": [x, y], "to": to, "ms": 500 if turns else 2000, "turns": turns},
                        f"turn the view {way} (with {o['id']})"
                        if turns
                        else f"hold {o['id']} {way} for 2 seconds: walk {({'up': 'forward', 'down': 'back'}).get(way, 'sideways to the ' + way)}",
                    )
                continue
            if o.get("action") in ("tap", "tap+drag", "drag"):
                if o["in_view"] and "tap" in o["action"]:
                    moves["tap " + o["id"]] = (
                        "tap",
                        {"object": o["id"]},
                        f"tap {o['id']}" + (f" ({o['title']})" if o.get("title") else ""),
                    )
            elif ready:
                if o["reachable"] and o["prompt"]:
                    moves["use " + o["id"]] = ("use", {"object": o["id"]}, f"use {o['id']} ({o['prompt']})")
                elif o["distance"] < 12:
                    moves["go " + o["id"]] = (
                        "walk",
                        {"object": o["id"]},
                        f"walk to {o['id']}, {o['distance']:.0f} m away",
                    )
        if ready and self.testing and self._walks():
            if self._level().get("walked_out", 0) < 2:
                moves["go on"] = ("roam", {}, "walk on by yourself to parts of this level where nobody has been yet")
            if (
                self.mind is not None
                and self.mind.provider is not None
                and self.mind.provider.sharp
                and self._glimpse()
            ):
                moves["go there"] = (
                    "toward",
                    {},
                    "walk to a place or thing you can see in the picture (you say which next)",
                )
        if not ready:  # in a first-person view a stray click is a shot, not a way on
            moves["tap middle"] = (
                "at",
                {"xy": [0.5, 0.5]},
                "tap the middle of the screen (closes 'tap to continue' messages)",
            )
        controls = self.profile.data.get("controls") or {}
        bare = (
            more and len(moves) <= 4 and not ready
        )  # hardly anything to press: the game may be played with swipes or keys
        if pieces := self._pieces():
            moves["drag a piece"] = (
                "drag",
                {},
                f"drag or swap one of the {len(pieces)} pieces (you choose which and where next)",
            )
        elif controls.get("swipe") or bare:
            for way, (dx, dy) in WAYS.items():
                moves["swipe " + way] = (
                    "swipe",
                    {"xy": [0.5 - dx * 0.2, 0.55 - dy * 0.15], "to": [0.5 + dx * 0.2, 0.55 + dy * 0.15]},
                    f"swipe {way} across the screen",
                )
        for key in controls.get("keys") or (("LeftArrow", "RightArrow", "Space", "W", "A", "S", "D") if bare else ()):
            moves["key " + key] = ("key", {"key": key, "ms": 350}, f"hold the {key} key for a moment")
        if (
            more
            and self.mind is not None
            and self.mind.provider is not None
            and self.mind.provider.sharp
            and self._glimpse()
        ):
            moves["point"] = ("point", {}, "touch something you can see in the picture that is not in this list")
        if self.keys["back"]:
            moves["key " + self.keys["back"]] = (
                "key",
                {"key": self.keys["back"]},
                f"press the {self.keys['back']} key (back or menu)",
            )
        return moves

    async def _left(self, how, target) -> bool:
        """The game closed properly right after the back key: the player chose to leave. That is no crash, and a player would open it again."""
        if how != "key" or target.get("key") != self.keys["back"] or self.session.process is None:
            return False
        try:
            code = await asyncio.wait_for(self.session.process.wait(), 5)
        except asyncio.TimeoutError:
            return False
        if code != 0 or self.launches > 6:
            return False
        self.session.note("left_by_back_key")
        await self._relaunch(0, {})
        return True

    async def _do(self, how, target):
        """One move, as a player would make it. The game lets go of a held clock by itself when it is touched."""
        self.frozen, self.fell_short = False, False
        if how in ("tap", "hold"):
            if "object" in target:
                item = next(
                    (o for o in self.session.state.get("objects", []) if o["id"] == target["object"] and o["in_view"]),
                    None,
                )
            else:
                item = self._ui(target)
                item = item and await self._steady(item, target)
            if item:
                result = await self.session.act(
                    how, 4, xy=item["xy"], target_hint=item["id"], ms=900 if how == "hold" else None
                )
                return "ui" not in target or item["id"].split("#")[0] in (
                    result.get("hit") or item["id"]
                )  # False: something else took the press
        elif how == "at":
            await self.session.act("tap", 4, xy=target["xy"])
        elif how == "steer":
            await self._push(target)
        elif how == "swipe":
            await self.session.act("drag", 5, xy=target["xy"], to=target["to"], ms=target.get("ms", 180))
        elif how == "use":
            await self.session.act("look_at", 6, object=target["object"])
            await self.session.act("key", 4, key=self.keys["use"], ms=80)
        elif how == "roam":
            await self._roam_on()
        elif how == "toward":
            r = await self.session.act("walk_to", 16, xy=target["xy"], distance=1.2)
            self.walked_on = {
                "stuck": "walked there but something is in the way",
                "as_near_as_it_gets": "walked as near as one can get",
            }.get(r.get("note"), "walked there" if r["status"] == "handled" else "could not walk there")
            self._stood_at(self._stands())
        elif how == "walk":
            r = await self.session.act(
                "walk_to", 20 if self._can("ghost") else 8, object=target["object"], distance=1.6
            )
            self.fell_short = r.get("note") in ("stuck", "as_near_as_it_gets")
        else:
            await self.session.act("key", 4, key=target["key"], ms=target.get("ms", 80))

    async def _explore(self, n, body):
        """Least-tried move first, ties by seed. Finds crashes, exceptions and dead ends; knows nothing of right and wrong."""
        end, avoid, tried, suggested = (
            self.clock.now() + body.get("seconds", 60),
            body.get("avoid") or [],
            self._known_routes(),
            {"asked": 0, "used": 0, "why": {}},
        )
        moves_done, places = 0, set()
        still, stood, since = time.monotonic(), self._stands(), set()
        while self.clock.now() < end:
            await self._heed(n)
            here, moves = self._place(), self._legal(avoid)
            fresh = here not in places
            places.add(here)
            if self.store is not None:
                self.store.do(
                    "insert into places values(?,?,?) on conflict do nothing", self.profile.id, here, self._label()
                )
            names = sorted(moves)
            least = min(tried.get((here, m), 0) for m in names)
            move = self.random.choice([m for m in names if tried.get((here, m), 0) == least])
            # The AI is asked where it can help: somewhere new. Asking on every move would make the search slower, not better.
            if self.mind is not None and self.mind.provider is not None and (fresh or body.get("ask") == "always"):
                suggested["asked"] += 1
                request = ai.Request(
                    f"q{moves_done}",
                    f"obs{self.session.state_rev}",
                    self.session.state_rev,
                    body.get("goal", "tìm trạng thái mới"),
                    names,
                    self._facts(),
                )
                wish, why = await ai.suggest(self.mind.provider, request, body.get("ai_seconds", 8))
                if wish and tried.get((here, wish), 0) > least + 2:
                    wish, why = None, "repeated"  # a model stuck on one idea must not stop the search
                if wish and request.state_rev == self.session.state_rev:
                    move, suggested["used"] = wish, suggested["used"] + 1
                else:
                    suggested["why"][why] = suggested["why"].get(why, 0) + 1
            tried[(here, move)] = tried.get((here, move), 0) + 1
            how, target, _ = moves[move]
            if how == "drag":
                how, target, _ = self._dragged(self.random.choice(self._pieces()), self.random.choice(list(WAYS)))
            rev = self.session.state_rev
            try:
                await self._do(how, target)
                await self.session.next_change(0.6)
            except Refused:
                pass
            except PlayerLost:
                if not await self._left(how, target):
                    raise
            moves_done += 1
            there = self._place()
            if self.store is not None:
                self._remember_route(here, move, there)
            since.add(move)
            # Walking counts as something the player can do, even when no fact changes.
            if self.session.state_rev != rev or max(abs(a - b) for a, b in zip(self._stands(), stood)) > 0.5:
                still, stood, since = time.monotonic(), self._stands(), set()
            elif time.monotonic() - still > 20 and (len(since) >= 5 or len(since) == len(moves)):
                self._record(
                    n,
                    "SYS-R04",
                    False,
                    {"đổi trạng thái": "trong 20 giây"},
                    {"đã thử không được": sorted(since), "scene": self._facts().get("scene")},
                    await self._photo(f"{n:02d}-dead-end"),
                )
                return
        self.mine["explore"] = {"moves": moves_done, "states": len(places), "ai": suggested}
        self._record(
            n,
            "SYS-R05",
            True,
            {"seconds": body.get("seconds", 60)},
            {"moves": moves_done, "states": len(places), "ai": suggested},
            await self._photo(f"{n:02d}-explore-end"),
        )

    def _known_routes(self) -> dict:
        """What earlier runs on this build already tried, so each run goes on from there instead of starting over."""
        if self.store is None:
            return {}
        key = (self.profile.id, self.build["id"])
        rows = self.store.all(
            "select source, action, sum(count) c from routes where project=? and build=? and epoch=? group by source, action",
            *key,
            self.store.epoch(*key),
        )
        return {(r["source"], r["action"]): r["c"] for r in rows}

    def _remember_route(self, here, move, there, was=None):
        key = (self.profile.id, self.build["id"])
        for place, label in ((here, was), (there, self._label())):
            if label:
                self.store.do("insert into places values(?,?,?) on conflict do nothing", self.profile.id, place, label)
        self.store.do(
            "insert into routes values(?,?,?,?,?,?,1) on conflict do update set count=count+1",
            *key,
            self.store.epoch(*key),
            here,
            move,
            there,
        )

    def _label(self) -> str:
        """The same facts that make a place, in words a person can read."""
        facts = self._facts()
        parts = [str(facts.get("scene"))]
        for k in self._marks():
            v = facts.get(k)
            if v is True:
                parts.append(k)
            elif v not in (None, "", False):
                parts.append(str(v))
        return " · ".join(parts)


SYSTEM_RULES = {
    "SYS-A01": {
        "rev": 1,
        "approval": "documented",
        "severity": "P2",
        "text": "Mọi chữ và nút nhìn thấy đủ, không bị che và bấm được trên các máy đã chọn.",
        "source": "ReproOwl",
    },
    "SYS-A02": {
        "rev": 1,
        "approval": "documented",
        "severity": "P3",
        "text": "Không khựng hình, không tạo rác bộ nhớ hay lệnh vẽ quá mức.",
        "source": "ReproOwl",
    },
    "SYS-A03": {
        "rev": 1,
        "approval": "documented",
        "severity": "P2",
        "text": "Model và prefab không thiếu, không hỏng, không nặng quá mức.",
        "source": "ReproOwl",
    },
    "SYS-A04": {
        "rev": 1,
        "approval": "draft",
        "severity": "P2",
        "text": "Game phản ứng như người chơi mong đợi.",
        "source": "ReproOwl",
    },
    "SYS-A05": {
        "rev": 1,
        "approval": "documented",
        "severity": "P2",
        "text": "Lỗi đã sửa thì không còn thấy nữa.",
        "source": "ReproOwl",
    },
    "SYS-A06": {
        "rev": 1,
        "approval": "documented",
        "severity": "P1",
        "text": "Console không có lỗi khi chơi.",
        "source": "ReproOwl",
    },
    "SYS-R07": {
        "rev": 1,
        "approval": "draft",
        "severity": "P2",
        "text": "Hình trên màn hình không có gì bất thường với người chơi.",
        "broken": "AI thấy có chỗ lạ trên màn hình",
        "source": "ReproOwl",
    },
    "SYS-R08": {
        "rev": 1,
        "approval": "documented",
        "severity": "P2",
        "text": "Chơi được tới mục tiêu đã giao, xác nhận bằng trạng thái game.",
        "source": "ReproOwl",
    },
    "SYS-R09": {
        "rev": 1,
        "approval": "draft",
        "severity": "P3",
        "text": "AI cho là đã xong, nhưng không có trạng thái nào để xác nhận.",
        "broken": "AI cho là đã xong, cần người xem lại",
        "source": "ReproOwl",
    },
    "SYS-R01": {
        "rev": 1,
        "approval": "documented",
        "severity": "P0",
        "text": "Game không tự thoát giữa phiên.",
        "broken": "Game tự thoát giữa phiên",
        "source": "ReproOwl",
    },
    "SYS-R02": {
        "rev": 1,
        "approval": "draft",
        "severity": "P1",
        "text": "Log không có exception chưa bắt.",
        "broken": "Log có exception chưa bắt",
        "source": "ReproOwl",
    },
    "SYS-R03": {
        "rev": 1,
        "approval": "draft",
        "severity": "P2",
        "text": "Không có hình bất thường chỉ kéo dài 1-3 frame.",
        "broken": "Có hình nghi bất thường chỉ kéo dài 1-3 frame",
        "source": "ReproOwl",
    },
    "SYS-R04": {
        "rev": 1,
        "approval": "draft",
        "severity": "P1",
        "text": "Người chơi luôn còn việc có thể làm.",
        "broken": "Người chơi có vẻ bị kẹt, không còn việc gì làm được",
        "source": "ReproOwl",
    },
    "SYS-R06": {
        "rev": 1,
        "approval": "documented",
        "severity": "P2",
        "text": "Theo dõi được ít nhất 90% số frame và không có hình nghi ngờ.",
        "source": "ReproOwl",
    },
    "SYS-R05": {
        "rev": 1,
        "approval": "documented",
        "severity": "P3",
        "text": "Lượt khám phá chạy hết thời gian mà không làm game thoát.",
        "source": "ReproOwl",
    },
}
