"""
The AI as a tester: it decides what is worth trying in this game now, plays, and keeps its eyes open on every screen it comes to.
Layout, speed, errors and models are measured. What only the AI noticed is asked about once more, and stays a question for a person.
"""

import asyncio
import re
import time
from pathlib import Path

from reproowl.brain import journey, playbook
from reproowl.brain.mind import FLAT
from reproowl.core import findings, guard, verdict
from reproowl.core.facts import judge, said_so
from reproowl.play import compare, repeat, sight
from reproowl.play.gaze import Gaze
from reproowl.play.helm import Enough
from reproowl.play.pilot import WAYS, Stuck
from reproowl.play.player import PlayerLost, Refused
from reproowl.targets.editors import Editor

MOST_SCREENS = 14
STUCK = 20  # seconds in which nothing the player tries changes anything
AHEAD = 8  # stretches looked over when asking how far the game has come
STRETCH = 420  # seconds one stretch of a journey may take in one run
BURST = 24  # the same button at most this often in a row
CRASHES = 3  # opened again at most this often in one test
LEAVES = [
    r"(?i)privacy|terms|facebook|google|rate.?us|share|quit|exit.?game|logout|sign.?out|delete.?(account|data)|thoát game|đăng xuất|xóa tài khoản"
]  # leads out of the game, or cannot be undone
CLAIM = re.compile(r"(?i)claim|collect|reward|bonus|gift|chest|daily|nhận|thưởng|quà|thu (tiền|vàng)|x ?[23]\b")
CLOCK = re.compile(
    r"^\D{0,16}\d{1,3}(:\d{2})+\D{0,3}$|^\d+ ?(s|giây|sec)$"
)  # runs by itself, so its change says nothing
DRILL = {
    "relaunch": "tắt hẳn rồi mở lại game",
    "interrupt": "có cuộc gọi giữa chừng",
    "double": "bấm hai lần thật nhanh",
}
VALUE = {
    "nan": "Số luôn là một con số đọc được",
    "raw": "Người chơi chỉ thấy chữ dành cho họ",
    "negative": "Không ít hơn 0",
    "over": "Không vượt mức tối đa",
}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "may"


def ours(log: dict) -> bool:
    """An error of ReproOwl's own plugin says nothing about the game."""
    first = next((x for x in (log.get("stack") or "").splitlines() if x.strip()), "")
    return bool(re.match(r"\s*(at )?ReproOwl\.", first)) or "ReproOwl:" in log["message"][:12]


def matters(file: str) -> bool:
    """Tests and the scenes a test run leaves behind are not part of what a player gets."""
    return not re.search(r"(?i)/tests?/|InitTestScene|\.meta$", file)


class Tour:
    """Remembers which button leads where, and says what to press next."""

    def __init__(self, tried: dict, random):
        self.tried, self.random = dict(tried), random  # (place, move) -> times
        self.missed = set()
        self.leads, self.has, self.burst, self.duds, self.changes = {}, {}, {}, {}, {}

    @staticmethod
    def blind(move: str) -> bool:
        """Not something the game shows: a swipe, a key, a tap on nothing in particular."""
        return not move.startswith(("press ", "tap ", "use ", "go ", "drag ")) or move == "tap middle"

    def answered(self, here, move, changed: set) -> bool:
        """Did the press do something? What changes whatever is pressed (a distance, a score on a clock) runs by itself and is no answer."""
        log = self.changes.setdefault(here, [])
        log.append((move, changed))
        del log[:-40]
        if len({m for m, _ in log}) < 3 or len(log) < 5:
            return bool(changed)
        return any(sum(k in c for _, c in log) < 0.8 * len(log) for k in changed)

    def went(self, here, move, there, did):
        self.tried[(here, move)] = self.tried.get((here, move), 0) + 1
        self.leads[(here, move)] = there
        if self.blind(move):
            self.duds[move] = 0 if did else self.duds.get(move, 0) + 1

    def _new(self, place) -> list[str]:
        return [m for m in self.has.get(place, ()) if not self.tried.get((place, m))]

    def next(self, here, moves) -> tuple[str, bool]:
        """(the move, whether to keep at it)."""
        self.has[here] = {m for m in moves if not self.blind(m)}
        if new := self._new(here):
            return self.random.choice(sorted(new)), False
        blind = [m for m in moves if self.blind(m) and not self.tried.get((here, m)) and self.duds.get(m, 0) < 2]
        if blind and self.random.random() < 0.3:
            return self.random.choice(sorted(blind)), False
        seen, line = {here}, [(here, None)]  # the nearest place where something was never pressed
        for place, first in line:
            if first and self._new(place):
                return first, False
            for (a, m), b in self.leads.items():
                if a == place and b not in seen and (first or m in moves):
                    seen.add(b)
                    line.append((b, first or m))
        if ways := self.has[here] or {
            m for m in moves if self.blind(m) and self.tried.get((here, m)) and not self.duds.get(m)
        }:
            least = min(self.burst.get((here, m), 0) for m in ways)
            name = self.random.choice(sorted(m for m in ways if self.burst.get((here, m), 0) == least))
            self.burst[(here, name)] = least + 1
            return name, True
        return min(sorted(moves), key=lambda m: (self.duds.get(m, 0), self.tried.get((here, m), 0))), False


class Tester(Gaze):
    """The third of a Play that judges the game as a whole. Uses Pilot's `_steer` to play."""

    testing = False

    def _begin_testing(self, body):
        self.testing, self.found, self.swept, self.back, self.oddities, self.told = True, {}, [], [], [], []
        self.freeze = body.get("freeze") or self.freeze
        self.devices = (
            [d for d in body.get("devices") or [] if d]
            if "devices" in self.session.hello.get("capabilities", [])
            else []
        )
        self.checks = set(body.get("checks") or ("ui", "perf", "look"))
        self.errors_seen = 0
        self.places_swept = set()
        self.owned = {}  # what the player owns, as last shown: not every screen shows it
        self.guard, self.dead = guard.Guard(), {"pulse": "", "since": self.clock.now(), "moves": set(), "said": set()}
        self._begin_looking()
        self._saw()

    def _thinks(self) -> bool:
        return self.mind is not None and self.mind.provider is not None

    # ---------------------------------------------------------------- the whole session

    async def _fell(self, e: PlayerLost) -> bool:
        """The game crashed. That is a finding with the way to it, and the test goes on in a new game."""
        if not await self._died(e):
            return False
        last = next((next(iter(s.values())) for s in reversed(self.whole) if not {"pause", "start"} & set(s)), {})
        thing = next(iter(last.values()), "") if isinstance(last, dict) else last
        f = findings.finding(
            "error",
            ["crash", str(thing)],
            f"Game tự thoát sau khi bấm {thing}" if thing else "Game tự thoát",
            "P0",
            f"{e} ở màn {self._label()}",
            {"screen": self._label()},
            {"path": list(self.whole), "check": "crash", "label": self._label()},
            expected={"cần": "Game không tự thoát"},
        )
        self.found.setdefault(findings.ident(self.profile.id, f), f)
        self.crashes = getattr(self, "crashes", 0) + 1
        if self.crashes > CRASHES:
            self.told.append(
                {"goal": "Chơi tiếp", "why": "", "result": f"dừng vì game tự thoát {self.crashes} lần", "moves": 0}
            )
            return False
        self._flashes()
        await self._relaunch(0, {})
        return True

    async def _auto(self, n, body):
        self._begin_testing(body)
        end = self.clock.now() + body.get("seconds", 480)
        if not self._thinks():
            try:
                await self._wander(n, end)
            except Enough:
                pass
            except PlayerLost as e:
                if not await self._died(e):
                    raise
            finally:
                await self._shapes_too(body)
                await self._end_testing(n)
            return
        known, missions, stuck = self.mind.known(self.profile.id), [], False
        learned = bool(known)
        try:
            planned = await self._warm_up(n, end, body, bool(known) or bool(body.get("wish")))
            missions = planned or [
                {
                    "goal": "Làm quen với game: mở mọi màn hình, bắt đầu chơi, thử thắng",
                    "until": [],
                    "why": "Lần đầu gặp game này",
                    "learn": True,
                }
            ]
            for k, m in enumerate(missions):
                if m.get("behind"):
                    continue  # the game went past it during an earlier one
                left = end - self.clock.now()
                if left < 25:
                    self.told.append({**m, "result": "chưa thử, hết giờ"})
                    continue
                self.on_step(f"Nhiệm vụ {k + 1}/{len(missions)}: {m['goal']}")
                if m.get(
                    "stretch"
                ):  # one after the other, as long as each takes; what is left over is for the next run
                    if stuck:
                        self.told.append({**m, "result": "chưa thử, còn kẹt ở chặng trước"})
                        continue
                    self.on_step(f"Chặng: {m['title']}")
                share = (
                    min(left, STRETCH)
                    if m.get("stretch")
                    else left
                    if m is missions[-1] and (learned or m.get("learn"))
                    else left / (len(missions) - k) * 1.2
                )
                share = min(left * 0.45, share) if m.get("learn") and not learned else min(left, share)
                try:
                    ahead = [x for x in missions[k : k + AHEAD] if x.get("stretch")] if m.get("stretch") else []
                    reached, moves = await self._mission(n, m, share, ahead)
                except PlayerLost as e:
                    if not await self._fell(e):
                        if e.crashed:
                            break
                        raise
                    reached, moves = False, self.played[-1]["moves"]
                self.told.append({**m, "result": "tới đích" if reached else "chưa tới đích", "moves": moves})
                if m.get("stretch"):
                    stuck = not reached
                    journey.came(
                        self.store, m["stretch"], self.mind.run, reached, m.get("verdict") or "", m.get("because") or ""
                    )
                    for x in [x for x in missions[k + 1 :] if x.get("behind")]:
                        if "result" not in x:
                            x["result"] = "tới đích"
                            self.told.append({**x, "moves": 0})
                            journey.came(
                                self.store,
                                x["stretch"],
                                self.mind.run,
                                True,
                                x.get("verdict") or "",
                                x.get("because") or "",
                            )
                if m.get("learn") and not learned:  # now that it knows the game it can choose for itself
                    learned = True
                    missions += await self._missions({**body, "wish": ""})
            if (
                end - self.clock.now() > 30 and not body.get("because") and not missions[0].get("stretch")
            ):  # a journey keeps its save where it stopped
                await self._wander(
                    n, end, lambda: False
                )  # the plan is done and there is time left: on to what nobody has tried
        except Enough:
            self.told.append({"goal": "Bạn kết thúc sớm", "why": "", "result": "dừng ở đây", "moves": 0})
        finally:
            await self._shapes_too(body)
            await self._end_testing(n, asked=body.get("wish") or "")

    async def _warm_up(self, n, end, body, plan) -> list[dict] | None:
        """Into the game and on, without waiting for anybody: buttons are tried and the level is walked while the AI makes up its mind."""
        left = end - self.clock.now()
        if body.get("journey") and (way := await self._missions(body)) and way[0].get("stretch"):
            return way
        if not plan or left < 40 or body.get("because"):
            return await self._missions(body) if plan else None
        began, until, thinking = self.clock.now(), self.clock.now() + min(120, left * 0.5), None

        def wanted() -> bool:
            nonlocal thinking
            if thinking is None and (
                self._pose() or self.clock.now() > began + 15
            ):  # best asked once the game has begun
                thinking = asyncio.create_task(self._missions(body))
            return thinking is not None and thinking.done() and (not self._walks() or self._level()["walked"] > 0)

        try:
            await self._wander(n, until, wanted)
            return await (thinking or self._missions(body))
        except BaseException:
            if thinking is not None:
                thinking.cancel()
            raise

    async def _missions(self, body) -> list[dict]:
        wish = body.get("wish") or ""
        if body.get("journey") and (way := journey.missions(self.store, self.profile.id)):
            if body.get("resume"):
                way[0]["goal"] = "Vào tiếp ván đang chơi dở (Tiếp tục), không bấm chơi mới. Rồi: " + way[0]["goal"]
            return way
        try:
            return await self.mind.charter(
                self.profile,
                wish,
                [f for f in body.get("changed") or [] if matters(f)],
                self._names() or {},
                journey.scenes(Path((self.profile.data.get("source") or {}).get("path") or "/nowhere")),
                only_changed=bool(body.get("because")),
                diff=body.get("diff") or "",
                here=dict(self._facts()),
                picture=self._glimpse() if self.mind.provider.sharp else None,
            )
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
            return [
                {
                    "goal": wish or "Chơi như người mới: bắt đầu, thử thắng rồi thử thua một màn",
                    "until": [],
                    "why": "AI chưa chọn được nhiệm vụ, dùng nhiệm vụ chung",
                }
            ]

    async def _mission(self, n, m, seconds, ahead=()):
        """Play there, do the drill, then ask whether what happened was right. Getting there alone proves nothing about the game."""
        if m.get("until") and judge(m["until"], self._facts(), self.mine)[0]:
            m["until"] = []  # true before it began, so it proves nothing
        before, card = dict(self._facts()), playbook.card(m.get("card") or "")
        right = (card or m).get("right") or ""
        try:
            await self._play(
                n,
                {
                    "goal": m["goal"],
                    "until": m.get("until") or [],
                    "seconds": seconds,
                    "moves": max(120, int(seconds)),
                    "learn": m.get("learn"),
                    "quiet": True,
                    "avoid": LEAVES,
                    "ahead": list(ahead),
                },
            )
        except Stuck as e:
            self.session.note("mission", goal=m["goal"], stuck=str(e))
        entry, log = self.played[-1], list(self.log_now)
        there, moves = entry["reached"] or entry["said"], entry["moves"]
        outcome, note = "missed", ""
        if (
            card
            and card["drill"]
            and self._worth(card["drill"])
            and (there or card["drill"] != "double" and moves >= 5)
        ):
            self.on_step(f"Phép thử: {DRILL[card['drill']]}")
            said, found = await self._drill(card["drill"], m)
            if said:
                log.append(f"{len(log) + 1}. (drill) {said}")
                there, outcome = True, "broken" if found else "unclear"
        if right and there and moves + bool(card and card["drill"]) > 0 and outcome != "broken" and self._thinks():
            shot = await self._photo(f"weigh-{len(self.played):02d}")
            try:
                w = await self.mind.weigh(
                    self.profile,
                    m["goal"],
                    right,
                    log,
                    said_so(before),
                    said_so(self._facts()),
                    str(self.folder / shot) if shot else None,
                )
                outcome, note = w["answer"], w["because"]
                if outcome == "broken":
                    f = findings.finding(
                        "logic",
                        ["card", (card or {}).get("id") or re.sub(r"\W+", " ", w["title"].lower())[:60]],
                        w["title"],
                        (card or {}).get("severity") or w["severity"],
                        w["observed"],
                        {"screen": self._label(), "reason": w["because"], "mission": m["goal"]},
                        {
                            "path": list(self.whole),
                            "place": self._place(),
                            "label": self._label(),
                            "check": "logic",
                            "question": f"{right} / {w['observed']}",
                        },
                        sure=False,
                        expected={"cần": right},
                        shot=shot,
                    )
                    self.found.setdefault(findings.ident(self.profile.id, f), f)
                    m["found"] = "Thấy có vấn đề: " + w["title"]
            except (PlayerLost, asyncio.CancelledError):
                raise
            except Exception as e:
                self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
        m["verdict"], m["because"] = outcome if right else "", note or entry.get("because") or ""
        if entry.get("passed", 0) > 1:
            shot = await self._photo(f"passed-{len(self.played):02d}")
            await asyncio.gather(*(self._passed(x, log, before, shot) for x in ahead[1 : entry["passed"]]))
        if card and self.store is not None:
            playbook.record(
                self.store, self.profile.id, card["id"], self.mind.run if self.mind else None, outcome, note
            )
        return entry["reached"] or entry["said"], moves

    async def _passed(self, m, log, before, shot):
        """A stretch the game left behind while the tester was busy with an earlier one: done, and judged from the same log. A doubt is only noted, as nobody was looking for it."""
        m["behind"], m["verdict"], m["because"] = True, "", "Đã đi qua trong lúc chơi chặng trước"
        if not m.get("right"):
            return
        try:
            w = await self.mind.weigh(
                self.profile,
                m["goal"],
                m["right"],
                log,
                said_so(before),
                said_so(self._facts()),
                str(self.folder / shot) if shot else None,
            )
            m["verdict"] = "held" if w["answer"] == "held" else "unclear"
            m["because"] = w["because"] or m["because"]
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])

    # ---------------------------------------------------------------- drills: done and measured by the runner, not by the AI

    def _worth(self, kind) -> bool:
        """In the Editor opening the game again takes as long as a good stretch of play: once a test is enough."""
        self.drilled = getattr(self, "drilled", set())
        return kind != "relaunch" or self.session.process is not None or kind not in self.drilled

    async def _drill(self, kind, m=None) -> tuple[str, bool]:
        self.drilled = getattr(self, "drilled", set()) | {kind}
        """(what happened, in words; whether something was measured to be wrong). Empty words: it could not be done here."""
        try:
            return await getattr(self, "_drill_" + kind)(m or {})
        except Refused as e:
            self.session.note("drill", kind=kind, refused=str(e))
            return "", False

    def _broke(self, kind, title, what, severity, wanted, sure, **recipe):
        f = findings.finding(
            "logic",
            ["drill", kind, title],
            title,
            severity,
            what,
            {"screen": self._label()},
            {
                "path": list(self.whole),
                "check": "drill",
                "drill": kind,
                "place": None,
                "label": self._label(),
                **recipe,
            },
            sure=sure,
            expected={"cần": wanted},
        )
        self.found.setdefault(findings.ident(self.profile.id, f), f)
        return f

    async def _drill_relaunch(self, m):
        await self._settle(1.5)  # a game saves a moment after it paid
        shown, path = guard.numbers(self._facts(), guard.KEPT), list(self.whole)
        before = {**getattr(self, "owned", {}), **shown}
        self.owned = {}
        if not before:
            return "", False
        await self._relaunch(0, {})
        best, end, dull = {}, time.monotonic() + 12, 0
        while time.monotonic() < end:  # it counts up while it loads, so the highest value seen is what it kept
            await self._settle(1.0)
            now = guard.numbers(self._facts(), guard.KEPT)
            best = {k: max(v, best.get(k, v)) for k, v in now.items()}
            if before.keys() <= best.keys():
                dull += 1
                if dull > 3:
                    break
        seen = {k: (v, best[k]) for k, v in before.items() if k in best}
        gone = {k: v for k, v in seen.items() if v[1] < v[0]}
        if not seen:
            return (
                "closed the game and opened it again; none of the values from before are shown on the first screen",
                False,
            )
        for k, (a, b) in gone.items():
            name = k.removeprefix("text.")
            self._broke(
                "relaunch",
                f"Mở lại game thì {name} bị tụt",
                f"{name} là {a:g} lúc tắt, mở lại chỉ còn {b:g}",
                "P0",
                "Mở lại game thì tiền và tiến trình còn nguyên",
                k in shown,
                before=path,
                name=k,
            )
        return "closed the game and opened it again: " + ", ".join(
            f"{k} {a:g} -> {b:g}" for k, (a, b) in seen.items()
        ), bool(gone)

    async def _drill_interrupt(self, m):
        if not self._can("interrupt"):
            return "", False
        owned = (*guard.KEPT, "lives")
        before = guard.numbers(self._facts(), owned)
        since = len([l for s in self.sessions for l in s.logs])
        await self.session.act("interrupt", 6, ms=2000)
        await self._settle(1.0)
        now = guard.numbers(self._facts(), owned)
        gone = {k: (v, now[k]) for k, v in before.items() if k in now and now[k] < v}
        self._moved()
        bad = [l for l in [l for s in self.sessions for l in s.logs][since:] if l["level"] in ("exception", "error")]
        for k, (a, b) in gone.items():
            name = k.removeprefix("text.")
            self._broke(
                "interrupt",
                f"Bị ngắt giữa chừng thì {name} bị tụt",
                f"{name} từ {a:g} còn {b:g} sau khi rời game 2 giây rồi quay lại",
                "P1",
                "Rời game rồi quay lại thì không mất gì",
                False,
                name=k,
            )
        return "a phone call took the player away for 2 seconds, then back: " + (
            ", ".join(f"{k} {a:g} -> {b:g}" for k, (a, b) in gone.items()) or "money, progress and lives unchanged"
        ) + (f", the log shows {len(bad)} errors" if bad else ""), bool(gone or bad)

    async def _drill_double(self, m):
        if not self._can("double"):
            return "", False
        options = [i for i in self.session.state.get("ui", []) if i["interactable"] and not i["covered"]]
        item = None
        if self._thinks() and m.get("goal") and options:
            pick = await self.mind.button(
                self.profile,
                m["goal"],
                [f"{i['id']}" + (f' "{i["text"][:60]}"' if i["text"] else "") for i in options],
                self._glimpse(),
            )
            item = options[pick] if pick >= 0 else None
        else:
            item = next((i for i in options if CLAIM.search(f"{i['id']} {i['text']}")), None)
        return await self._twice(item) if item else ("", False)

    async def _twice(self, item):
        """Two fast presses. What the purse did after the first and after the second tells whether one reward was paid twice."""
        before = guard.numbers(self._facts(), ("money",))
        self.whole.append({"tap": {"ui": item["id"]}})
        self.path.append({"tap": {"ui": item["id"]}})
        between = guard.numbers(
            ((await self.session.act("double", 5, xy=item["xy"], target_hint=item["id"])).get("data") or {}).get(
                "between"
            )
            or {},
            ("money",),
        )
        await self._settle(1.2)
        after, twice = guard.numbers(self._facts(), ("money",)), []
        for k, v in before.items():
            first, second = between.get(k, v) - v, after.get(k, v) - between.get(k, v)
            if first > 0 and 0.8 < second / first < 1.3 and CLAIM.search(f"{item['id']} {item['text']}"):
                twice.append((k, v, first, after[k]))
        for k, v, first, end in twice:
            self._broke(
                "double",
                f"Bấm nhanh hai lần {item['id']} thì được thưởng hai lần",
                f"{k.removeprefix('text.')} từ {v:g} lên {end:g}, trong khi một lần chỉ được {first:g}",
                "P1",
                "Một phần thưởng chỉ được nhận một lần",
                False,
                ui=item["id"],
                name=k,
            )
        self._moved()
        return f"pressed {item['id']} twice as fast as possible: " + (
            ", ".join(f"{k} {v:g} -> {between.get(k, v):g} -> {after.get(k, v):g}" for k, v in before.items())
            or f"{self._effect({}, self._scene())[:200]}"
        ), bool(twice)

    # ---------------------------------------------------------------- without an AI: every button in turn, with the same eyes

    async def _wander(self, n, end, wanted=None):
        """
        The way a tester works through an unknown game: first every button that was never pressed, going back to where one is left; then each
        button over and over until it stops doing anything, which is what empties a purse or a magazine. Knows nothing of goals.
        """
        began, places, entry = (
            self.clock.now(),
            set(),
            {
                "goal": "Vào game, bấm thử và đi thử trong lúc AI lên kế hoạch"
                if wanted
                else "Bấm thử mọi nút, không cần AI",
                "until": [],
                "reached": True,
                "said": False,
                "moves": 0,
                "places": 0,
            },
        )
        self.played.append(entry)
        due, doubled, tour, burst = (
            [] if wanted else [(0.35, "interrupt"), (0.7, "relaunch"), (0.85, "interrupt")],
            set(),
            Tour(self._known_routes(), self.random),
            None,
        )
        if not wanted and not self._can("interrupt"):  # an older plugin in this build
            due = [d for d in due if d[1] != "interrupt"]
            self.told.append(
                {
                    "goal": "Phép thử: có cuộc gọi giữa chừng, bấm hai lần thật nhanh",
                    "why": "Plugin trong bản này là bản cũ. Build lại để thử được.",
                    "result": "chưa thử được",
                    "moves": 0,
                }
            )
        while self.clock.now() < end and not (wanted and wanted()):
            await self._heed(n)
            here = self._place()
            if here not in places:
                places.add(here)
                await self._arrived(n, here)
                here = self._place()
            await self._gaze()
            still = self.clock.now() - self.dead["since"]
            if (
                due and self.clock.now() - began > (end - began) * due[0][0] and (still < 6 or still > STUCK + 5)
            ):  # a game that seems stuck is looked at first: a restart would hide it
                kind, burst = due.pop(0)[1], None
                self.on_step(f"Phép thử: {DRILL[kind]}")
                try:
                    said, bad = await self._drill(kind)
                except PlayerLost as e:
                    if not await self._fell(e):
                        raise
                    continue
                if not said and len(due) < 6 and end - self.clock.now() > 15:
                    due.insert(
                        0, ((self.clock.now() - began + 6) / (end - began), kind)
                    )  # nothing to measure here; elsewhere there may be
                if said:
                    self.told.append(
                        {
                            "goal": f"Phép thử: {DRILL[kind]}",
                            "why": "Làm và đo tự động",
                            "result": "có vấn đề" if bad else "ổn",
                            "moves": 0,
                        }
                    )
                continue
            moves = {
                k: v for k, v in self._legal(LEAVES, True).items() if v[0] not in ("point", "toward")
            }  # these need somebody who sees
            if not moves:
                if wanted and not wanted() and still > 8 and not self._walks():
                    break  # the end of the game, and nothing to do in it
                await self._settle(1.0)
                await self._alive(n, "wait", moves)
                continue
            if still > 5:  # nothing answers: go through what is left, each once
                name, burst = min(sorted(moves), key=lambda k: (k in self.dead["moves"], tour.blind(k))), None
            elif burst and burst[0] in moves and burst[1] < BURST:
                name, burst = burst[0], (burst[0], burst[1] + 1)
            else:
                name, again = tour.next(here, moves)
                burst = (name, 1) if again else None
            how, target, doing = moves[name]
            if how == "drag":
                how, target, doing = self._dragged(self.random.choice(self._pieces()), self.random.choice(list(WAYS)))
            self.on_step(f"Đã bấm {entry['moves']} lần, gặp {len(places)} nơi")
            before, stood, item = (
                dict(self._facts()),
                self._scene(),
                self._ui(target) if how == "tap" and "ui" in target else None,
            )
            try:
                if (
                    item
                    and item["id"] not in doubled
                    and CLAIM.search(f"{item['id']} {item['text']}")
                    and self._can("double")
                ):
                    doubled.add(item["id"])
                    await self._twice(item)
                else:
                    self._keep(how, target, 0)
                    landed = await self._do(how, target)
                    if landed is False and (here, name) not in tour.missed:
                        tour.missed.add((here, name))  # not what was meant, so not yet tried
                        tour.tried[(here, name)] = tour.tried.get((here, name), 0) - 1
                    await self._settle(0.3 if burst and burst[1] > 1 else 0.7)
            except Refused:
                tour.went(here, name, here, False)
                continue
            except PlayerLost as e:
                if not await self._left(how, target):
                    if not await self._fell(e):
                        raise
                    tour.went(here, name, here, False)
                    burst = None
                    continue
            there, now = self._place(), self._facts()
            did = there != here or tour.answered(
                here,
                name,
                {k for k in {**before, **now} if before.get(k) != now.get(k) and not CLOCK.match(str(now.get(k)))},
            )
            did = did or bool(getattr(self, "walked_on", ""))
            tour.went(here, name, there, did)
            if burst and not did:
                burst = None
            entry |= {"moves": entry["moves"] + 1, "places": len(places)}
            self._think(
                {"why": "Bấm dồn một nút" if burst else "Bấm thử", "odd": ""}, doing, self._effect(before, stood), 0
            )
            self._moved()
            if self.store is not None:
                self._remember_route(here, name, there)
            if await self._alive(
                n, name, moves
            ):  # stuck and written down: a player would start over, and there may be more to see
                burst = None
                await self._relaunch(0, {})
                self.dead |= {"pulse": "", "since": self.clock.now(), "moves": set()}
        self.told.insert(
            0,
            {
                "goal": entry["goal"],
                "why": "Để không phút nào đứng chờ" if wanted else "Chưa nối AI nên chỉ bấm thử và đo",
                "result": f"{len(places)} nơi",
                "moves": entry["moves"],
            },
        )

    # ---------------------------------------------------------------- watching a person play

    async def _watch(self, n, body):
        """The person plays, everything is measured as they go, and their presses become the way back to each problem."""
        self._begin_testing(body)
        self.devices = []  # swapping phones under someone's hands is no help
        if not self._can("hands"):
            raise Stuck("Plugin trong game này là bản cũ, chưa cho bạn chơi được. Cập nhật plugin hoặc build lại.")
        await self.session.act("hands", 4, who="person")
        self.hands = "person"
        entry = {
            "goal": "Bạn chơi, ReproOwl quan sát",
            "until": [],
            "reached": True,
            "said": False,
            "moves": 0,
            "places": 0,
        }
        self.played.append(entry)
        end, places = self.clock.now() + body.get("seconds", 1800), set()
        try:
            while self.clock.now() < end and not self.enough.is_set():
                self.on_step("Bạn đang chơi. Bấm Xong khi chơi đủ.")
                here = self._place()
                if here not in places:
                    places.add(here)
                    await self._arrived(n, here)
                self._moved()
                entry |= {"moves": sum(1 for t in self.thoughts if t.get("you")), "places": len(places)}
                try:
                    await asyncio.wait_for(self.enough.wait(), 0.5)
                except asyncio.TimeoutError:
                    pass
                self.session.check()
        finally:
            self.told.append(
                {
                    "goal": entry["goal"],
                    "why": "Đo giao diện, tốc độ, Console và số liệu trong lúc bạn chơi",
                    "result": f"{entry['places']} nơi",
                    "moves": entry["moves"],
                }
            )
            await self._end_testing(n)

    # ---------------------------------------------------------------- what needs no opinion

    def _saw(self):
        """Every state the game reports passes here."""
        if not self.testing:
            return
        self.owned |= guard.numbers(self._facts(), guard.KEPT)
        for f in self.guard.look(
            self._facts(),
            self.session.state.get("ui", []),
            (time.monotonic(), len(self.whole), self._place(), self._label()),
        ):
            at, steps, place, label = f["mark"]
            if self.hands == "person":  # their press is told a moment after what it changed
                steps = max([steps, *(n for t, n in self.strokes if t <= at + 0.3)])
            g = findings.finding(
                "logic",
                ["value", f["check"], f["name"]],
                f["title"],
                f["severity"],
                f["what"],
                {"screen": label, "object": f["name"]},
                {
                    "path": self.whole[:steps],
                    "check": "value",
                    "value": f["check"],
                    "name": f["name"],
                    "place": place,
                    "label": label,
                },
                sure=f["sure"],
                expected={"cần": VALUE[f["check"]]},
            )
            if self.found.setdefault(findings.ident(self.profile.id, g), g) is g:
                self.unseen.append(g)

    async def _alive(self, n, move, moves) -> bool | None:
        """Nothing the player can do changes anything any more: said once per place, and only after everything was tried."""
        if not self.testing or self.hands == "person":
            return
        if (wait := self.guard.pending()) > 0:
            await self._settle(wait + 0.1)
            self._saw()
        d, facts = self.dead, self._facts()
        for f in self.unseen:  # a picture of what the numbers said
            f["shot"] = f["shot"] or await self._photo(f"value-{len(self.found):02d}")
        self.unseen.clear()
        pulse = str(
            [
                self._room(),
                self._stands(),
                self.pushes,
                sorted((k, str(v)) for k, v in facts.items() if not CLOCK.match(str(v))),
            ]
        )
        if pulse != d["pulse"]:
            d |= {"pulse": pulse, "since": self.clock.now(), "moves": set()}
            return
        d["moves"].add(move)
        here = self._place()
        if self.clock.now() - d["since"] < STUCK or here in d["said"] or not set(self._legal(LEAVES)) <= d["moves"]:
            return
        d["said"].add(here)
        f = findings.finding(
            "logic",
            ["stuck", here],
            "Người chơi có vẻ bị kẹt, bấm gì cũng không đổi",
            "P1",
            f"Đã thử {len(d['moves'])} thao tác trong {self.clock.now() - d['since']:.0f} giây ở màn {self._label()}, không có gì thay đổi",
            {"screen": self._label(), "tried": sorted(d["moves"])},
            {"path": list(self.whole), "place": here, "label": self._label(), "check": "stuck"},
            sure=False,
            expected={"cần": "Người chơi luôn còn việc có thể làm"},
            shot=await self._photo(f"stuck-{len(d['said'])}"),
        )
        self.found.setdefault(findings.ident(self.profile.id, f), f)
        return True

    # ---------------------------------------------------------------- at every new screen, after every move

    async def _arrived(self, n, here):
        if not self.testing or here in self.places_swept or len(self.places_swept) >= MOST_SCREENS:
            return
        self.places_swept.add(here)
        if self.launches == 1:  # on a new save, so it can be walked again on a new save
            self.ways.setdefault(here, list(self.whole))
        label = self._label()
        await self._settle(0.8)
        if self._place() != here:
            self.places_swept.discard(here)  # it was only passing through
            return
        self._saw()
        shots = []
        if "ui" in self.checks:
            shots = await self._sweep(len(self.places_swept), here, label, self.devices)
        if (
            "look" in self.checks and self._thinks() and self.mind.provider.sharp and not self._pose()
        ):  # inside a 3D world `_gaze` looks, with questions about real places
            shot = shots[0] if shots else await self._photo(f"screen-{len(self.places_swept):02d}")
            if shot:
                self.back.append(asyncio.create_task(self._eye(shot, label, here, list(self.whole))))

    async def _sweep(self, k, here, label, devices) -> list[str]:
        """The same moment on every phone in turn. Measured on each; a fault on five phones is one fault."""
        shots, seen = [], {}
        self.on_step(f"Soi màn {label}" + (f" trên {len(devices)} máy" if devices else ""))
        for device in devices or [""]:
            try:
                if device and (await self.session.act("device", 8, device=device))["status"] != "handled":
                    continue
                audit = (await self.session.act("audit", 5)).get("data") or {}
                shot = await self._photo(f"screen-{k:02d}-{slug(device) if device else 'goc'}")
            except Refused:
                continue
            shots.append(shot) if shot else None
            faults = [f for f in audit.get("findings") or [] if f["kind"] in findings.UI]
            for f in faults:
                entry = seen.setdefault(
                    (f["kind"], re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"])), {"text": f["text"], "devices": {}}
                )
                entry["devices"][device or "màn hiện tại"] = (f["what"], f["rect"], shot)
            self.swept.append(
                {
                    "screen": label,
                    "scene": self._facts().get("scene"),
                    "device": device,
                    "shot": shot,
                    "places": audit.get("places"),
                    "size": audit.get("viewport"),
                    "safe": audit.get("safe"),
                    "faults": [{k: f[k] for k in ("kind", "object", "what", "text", "rect")} for f in faults[:20]],
                }
            )
        if devices and self.devices:  # play on where it was
            try:
                await self.session.act("device", 8, device=self.devices[0])
            except Refused:
                pass
        for f in findings.of_layout(seen, list(self.whole), here, label):
            self.found.setdefault(findings.ident(self.profile.id, f), f)
        return shots

    def _moved(self):
        """After every move: did the game's own log complain?"""
        if not self.testing:
            return
        self._saw()  # a fault that was too fresh a moment ago may have sat long enough by now
        self._flashes()
        bad = [l for s in self.sessions for l in s.logs if l["level"] in ("exception", "error", "assert")]
        for l in bad[self.errors_seen :]:
            if ours(l):
                if len(self.mishaps) < 20 and (said := l["message"].strip()[:200]) not in self.mishaps:
                    self.mishaps.append(said)
                continue
            first = l["message"].strip().splitlines()[0][:200] if l["message"].strip() else "lỗi không tên"
            at = next(
                (x.strip() for x in (l.get("stack") or "").splitlines() if "(at Assets/" in x or "Assets/" in x), ""
            )
            f = findings.finding(
                "error",
                [re.sub(r"\d+", "#", first), re.sub(r":\d+", "", at)],
                first,
                "P1" if l["level"] == "exception" else "P2",
                first + (f" tại {at}" if at else ""),
                {
                    "screen": self._label(),
                    "log": (l["message"] + "\n" + (l.get("stack") or ""))[:1500],
                    "level": l["level"],
                    "strip": l.get("strip"),
                },
                {"path": list(self.whole), "check": "error", "message": first},
                expected={"cần": "Không có lỗi trong Console"},
            )
            self.found.setdefault(findings.ident(self.profile.id, f), f)
        self.errors_seen = len(bad)
        for s in self.sessions:
            for p in s.perf:
                for slow in p.get("slow") or []:
                    slow.setdefault("path_at", len(self.whole))

    async def _eye(self, shot, label, here, path):
        """One look at a picture, while the game goes on."""
        try:
            file = self.folder / shot
            problems = await self.mind.flaws(self.profile, await asyncio.to_thread(sight.parts, file))
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
            return
        self.looks += 1
        for p in problems:
            try:  # models like to find something: only what is still seen from close up is kept
                if not (
                    sure := await self.mind.flawed(
                        self.profile, await asyncio.to_thread(sight.close_up, file, p["box"]), p
                    )
                ):
                    continue
            except Exception:
                continue
            (x1, y1, x2, y2), said = p["box"], FLAT[sure["fault"]][1]
            f = findings.finding(
                "look",
                ["flat", label, sure["fault"], round((x1 + x2) * 3), round((y1 + y2) * 3)],
                f"{p['thing'].rstrip('. ')}: {said}",
                "P2",
                sure["because"],
                {
                    "screen": label,
                    "devices": self.devices[:1],
                    "votes": sure["votes"],
                    "rect": [round(v, 3) for v in (x1, y1, x2 - x1, y2 - y1)],
                },
                {
                    "path": path,
                    "place": here,
                    "label": label,
                    "check": "look",
                    "question": f"{p['thing']}: {said}. {p['what']}",
                },
                sure=False,
                expected={"cần": sure["like"]},
                shot=shot,
            )
            self.found.setdefault(findings.ident(self.profile.id, f), f)

    # ---------------------------------------------------------------- what it all comes to

    async def _end_testing(self, n, asked=""):
        self._moved()
        try:
            compare.save(self.folder, self.swept)
            self.swept = [
                {k: v for k, v in x.items() if k != "places"} for x in self.swept
            ]  # kept beside the pictures, too much for the database
        except OSError as e:
            self.session.note("compare", error=str(e))
        self.on_step("Đang xem lại những gì đã thấy")
        await self._last_looks()
        await asyncio.gather(*(self._judge(o) for o in self.oddities[:6]), return_exceptions=True)
        await asyncio.gather(
            *(
                self._name_flash(f)
                for f in list(self.found.values())[:40]
                if f["recipe"].get("check") == "flash" and len(f["spot"].get("frames") or []) == 3
            ),
            return_exceptions=True,
        )
        perf = [p for s in self.sessions for p in s.perf]
        if "perf" in self.checks:
            editor = Editor.open.get(self.profile.id)
            phone = bool(editor and (editor.about.get("portrait") or editor.about.get("target") in ("iOS", "Android")))
            for f in findings.of_perf(perf, phone, list(self.whole), ""):
                self.found.setdefault(findings.ident(self.profile.id, f), f)
        await self._bind_strips()
        self.out.findings = list(self.found.values())
        kinds = (
            {f["kind"] for f in self.out.findings if f["sure"] and f["severity"] in ("P0", "P1")},
            {f["kind"] for f in self.out.findings},
        )
        idle = not any("start" not in s for s in self.whole) and not any(
            p["moves"] for p in self.played
        )  # nothing was played, so nothing was shown to be fine
        for kind, rule in (("error", "SYS-A06"), ("ui", "SYS-A01"), ("perf", "SYS-A02"), ("logic", "SYS-A04")):
            if kind in ("ui", "perf") and kind not in self.checks:
                continue
            mine = [f for f in self.out.findings if f["kind"] == kind or kind == "logic" and f["kind"] == "look"]
            self.out.checks.append(
                {
                    "step": n,
                    "rule": rule,
                    "rule_rev": 1,
                    "verdict": verdict.FAIL
                    if kind in kinds[0]
                    else verdict.REVIEW
                    if mine
                    else verdict.BLOCKED
                    if idle
                    else verdict.PASS,
                    "expected": {},
                    "observed": {"vấn đề": len(mine)},
                    "shot": None,
                    "scene": self._facts().get("scene"),
                }
            )
        if not self._thinks():
            return
        try:
            self.summary = await self.mind.sum_up(
                self.profile,
                asked,
                self.told
                or [
                    {"goal": p["goal"], "result": "tới đích" if p["reached"] else "chưa tới đích", "moves": p["moves"]}
                    for p in self.played
                ],
                [
                    f"[{f['severity']}] {f['title']}: {f['what']}" + ("" if f["sure"] else " (AI nghi ngờ)")
                    for f in self.out.findings
                ],
                self.thoughts,
            )
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])

    async def _name_flash(self, f):
        """The three frames side by side say more than one of them, and a problem needs a name one can look for."""
        three = [self.folder / x for x in f["spot"]["frames"]]
        stem = three[1].stem.removesuffix("-odd")
        cuts, framed = self.folder / f"{stem}-cuts.png", self.folder / f"{stem}-where.png"
        if not (how := sight.flashed(*three, cuts, framed)):
            return
        f["shot"] = cuts.name
        thing = await self.mind.framed(self.profile, str(framed)) if self._thinks() and self.mind.provider.sharp else ""
        if thing:
            f["title"], f["what"] = f"{f['title']}: {thing} {how}"[:140], f"{thing} {how}. {f['what']}"

    async def _judge(self, odd):
        """What struck the AI while playing, weighed again with the log in hand."""
        try:
            j = await self.mind.judge_odd(
                self.profile,
                odd["text"],
                odd["log"],
                said_so(odd["facts"]),
                str(self.folder / odd["shot"]) if odd["shot"] else None,
            )
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
            return
        if j["real"]:
            f = findings.finding(
                "logic",
                [odd["place"], re.sub(r"\W+", " ", j["title"].lower())[:60]],
                j["title"],
                j["severity"],
                j["observed"],
                {"screen": odd["label"], "reason": j["because"]},
                {
                    "path": odd["path"],
                    "place": odd["place"],
                    "label": odd["label"],
                    "check": "logic",
                    "question": f"{j['expected']} / {j['observed']}",
                },
                sure=False,
                expected={"cần": j["expected"]},
                shot=odd["shot"],
            )
            self.found.setdefault(findings.ident(self.profile.id, f), f)

    # ---------------------------------------------------------------- one problem again

    async def _start(self, n, body):
        """Where a way begins when it is not a new game. The launch has already seen to it."""

    async def _follow(self, n, path, place, label, strict=False):
        """The way there as it was walked. Where the game no longer answers to it, the AI finds its own."""
        presses, k = len([s for s in path if not {"pause", "start"} & set(s)]), 0
        self.earlier = None
        try:
            for s in path:
                kind, body = next(iter(s.items()))
                if self.trail is not None:  # being counted: remember every screen passed, so that detours can be found
                    await self._settle(0.3)
                    self.trail.append(self._place())
                if kind not in ("pause", "start"):
                    k += 1
                    self.reel and self.reel.say(k, presses, s)
                    if k == presses and self.compares:
                        self.earlier = await self._photo("before")
                await getattr(self, "_" + kind)(n, dict(body) if isinstance(body, dict) else {"_": body})
            await self._settle(1.0)
            if self.trail is not None:
                self.trail.append(self._place())
        except Stuck as e:
            if strict:
                raise
            self.own = True
            self.session.note("follow", stuck=str(e))
        if strict:
            if place and self._place() != place:
                raise Stuck("không tới đúng màn đó")
            return
        if place and self._place() != place:
            self.own = True
            self.on_step(f"Đường cũ không còn tới màn {label}, AI đang tự tìm")
            await self._play(
                n, {"goal": f"Go to the screen: {label}", "until": [], "place": place, "seconds": 150, "quiet": True}
            )
            if not self.played[-1]["reached"]:
                raise Stuck(f"không tới lại được màn {label}")

    async def _recheck(self, n, body):
        """Is this problem still there? Only that. What cannot be reached is not called fixed."""
        counted = "strict" in body
        self.trail, self.own, self.moment = [] if counted else None, False, None
        self.oddities = []  # the AI may have to find part of the way itself
        self.reel = repeat.Reel(self) if body.get("clip") else None
        try:
            await self._look_once_more(n, body)
        finally:
            r = self.mine.setdefault("recheck", {"still": None, "seen": ""})
            clip = await self.reel.end("clip.gif" if r["still"] else None) if self.reel else None
            if counted:
                bad = [
                    l for s in self.sessions for l in s.logs if l["level"] in ("error", "exception") and not ours(l)
                ][-3:]
                if self.moment and self.moment not in self.strips and not self.session.lost:
                    await self._settle(1.0)
                r |= {
                    "strip": self.strips.get(self.moment),
                    "trail": self.trail,
                    "own": self.own,
                    "clip": clip,
                    "log": "\n\n".join(f"{l['message']}\n{l.get('stack') or ''}".strip()[:700] for l in bad),
                    "place": self.trail[-1] if self.trail else None,
                }

    async def _look_once_more(self, n, body):
        r, still, seen, shot = body["recipe"], None, "", None
        self.devices, self.checks = [], set()
        check = r.get("check")
        self.compares = check == "claim"
        since = len([l for s in self.sessions for l in s.logs])
        try:
            await self._follow(
                n,
                r.get("path") or [],
                None if check == "crash" else body.get("at") or r.get("place"),
                r.get("label"),
                bool(body.get("strict")),
            )
            if check == "crash":
                await self._settle(3.0)
        except PlayerLost as e:
            if check != "crash" or not await self._died(e):
                raise
            still = True
        if check in findings.UI:
            if (
                r.get("device")
                and not (r.get("size") and self.session.process)
                and "devices" not in self.session.hello.get("capabilities", [])
            ):
                raise Stuck(f"lỗi này thấy trên {r['device']}, phải test lại trong Unity Editor")
            if r.get("device") and not r.get("size"):
                await self.session.act("device", 8, device=r["device"])
            faults = []
            for _ in range(2):  # an animation on the way in is not the layout
                await self._settle(0.8)
                faults = (
                    ((await self.session.act("audit", 5)).get("data") or {}).get("findings") or []
                    if self._can("audit") or not r.get("size")
                    else self._outside()
                )
            hit = next(
                (
                    f
                    for f in faults
                    if f["kind"] == check and re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"]) == r["object"]
                ),
                None,
            )
            still, seen = hit is not None, hit["what"] if hit else "không còn"
            shot = await self._photo("recheck")
        elif check in ("flash", "pink", "blank", "world", "gone", "motion"):
            still, seen, shot = await self._look_again(r)
        elif check == "crash":
            still, seen = bool(still), "game lại tự thoát" if still else "không còn tự thoát"
        elif check == "value":
            await self._settle(guard.SITTING + 1)
            hit = next(
                (
                    f
                    for f in guard.faults(self._facts(), self.session.state.get("ui", []))
                    if (f["check"], f["name"]) == (r["value"], r["name"])
                ),
                None,
            )
            still, seen = hit is not None, hit["what"] if hit else "không còn"
            shot = await self._photo("recheck")
        elif check == "drill":
            self.found, self.told, self.oddities = {}, [], []
            said, bad = await (
                self._twice(item)
                if r["drill"] == "double" and (item := self._ui({"ui": r.get("ui")}))
                else self._drill(r["drill"])
            )
            if not said:
                raise Stuck("chưa tới được chỗ để thử lại")
            still, seen = bad, next(iter(self.found.values()))["what"] if self.found else "không còn"
            shot = await self._photo("recheck")
        elif check == "stuck":
            rev = [self._place(), dict(self._facts())]
            for how, target, _ in list(self._legal(LEAVES).values())[:12]:
                await self._do(how, target)
                await self._settle(0.8)
            still = rev == [self._place(), dict(self._facts())]
            seen, shot = "vẫn không có gì thay đổi" if still else "đã có phản hồi", await self._photo("recheck")
        elif check == "error":
            await self._settle(2.0)
            logs = [l for s in self.sessions for l in s.logs][since:]
            hit = next(
                (
                    l
                    for l in logs
                    if re.sub(r"\d+", "#", l["message"].strip().splitlines()[0][:200] if l["message"].strip() else "")
                    == re.sub(r"\d+", "#", r["message"])
                ),
                None,
            )
            still, seen = hit is not None, hit["message"][:200] if hit else "không còn trong Console"
            self.moment = hit and hit.get("strip")
        elif check in ("slow", "garbage", "draw_calls", "triangles", "set_pass"):
            await self._settle(8.0)
            perf = [p for s in self.sessions for p in s.perf]
            if not perf:
                raise Stuck("chưa đo được hiệu năng")
            if check == "slow":
                hits = [
                    s
                    for p in perf
                    for s in p.get("slow") or []
                    if s.get("calls") and findings.call(s["calls"][0].get("path") or s["calls"][0]["name"]) == r["call"]
                ]
                still, seen = bool(hits), f"{len(hits)} lần khựng do lệnh này"
            elif check == "garbage":
                v = sum(
                    g["bytes"] for p in perf for g in p.get("garbage") or [] if findings.call(g["path"]) == r["call"]
                ) / len(perf)
                still, seen = v > r["limit"], f"trung bình {v / 1024:.1f} KB mỗi khung"
            else:
                v = sum(p.get(check) or 0 for p in perf) / len(perf)
                still, seen = v > r["limit"], f"trung bình {v:.0f}"
        else:
            shot = await self._photo("recheck")
            if self.mind is None or self.mind.provider is None:
                raise Stuck("cần AI để xem lại lỗi này")
            answer = await self.mind.still_there(
                self.profile,
                r.get("question") or "",
                self._facts(),
                str(self.folder / shot) if shot else None,
                str(self.folder / self.earlier) if self.earlier and not self.own else None,
            )
            still, seen = {"yes": True, "no": False}.get(answer["answer"]), answer["because"]
        self.mine["recheck"] = {"still": still, "seen": seen}
        self.out.checks.append(
            {
                "step": n,
                "rule": "SYS-A05",
                "rule_rev": 1,
                "verdict": verdict.BLOCKED if still is None else verdict.FAIL if still else verdict.PASS,
                "expected": {"cần": "Không còn lỗi"},
                "observed": {"thấy": seen},
                "shot": shot,
                "scene": self._facts().get("scene"),
            }
        )
