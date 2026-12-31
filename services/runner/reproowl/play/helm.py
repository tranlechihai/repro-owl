"""
The person's hand on a running test: say something to the AI, stop the clock, take the controls and give them back.
What the person did is written down like the AI's own presses, so it can be walked again.
"""

import asyncio
import time

from reproowl.core.store import now
from reproowl.play.player import PlayerLost, Refused


class Enough(Exception):
    """The person has seen enough: end here and keep what was found."""


class Helm:
    """The part of a Play that listens. `_heed` is the one place where the AI looks up from the game."""

    def _begin_helm(self):
        self.orders, self.hints, self.talk = [], [], []
        self.hands, self.frozen, self.rushed, self.froze = "owl", False, 0, 0
        self.pressed, self.told_state = None, {}
        self.enough, self.unseen, self.strokes = asyncio.Event(), [], []

    # ---------------------------------------------------------------- asked for from outside

    def _can(self, what) -> bool:
        return self.session is not None and what in self.session.hello.get("capabilities", [])

    async def tell(self, text: str):
        self.talk.append({"who": "you", "text": text, "at": now()})
        self.session.note("told", text=text)
        self.orders.append(text)

    async def hold(self):
        """The game stops where it is, at once when it can."""
        self.clock.hold()
        self.session.note("held")
        if self._can("freeze"):
            try:
                await self.session.act("freeze", 3, on=True)
            except (Refused, PlayerLost):
                pass  # in the middle of a press; `_heed` does it as soon as that is over

    async def go(self):
        if self.hands == "person":
            self.hands = "owl"
            await self.session.act("hands", 4, who="owl")
        elif self._can("freeze"):
            try:
                await self.session.act("freeze", 3, on=False)
            except Refused:
                pass
        self.session.note("goes_on")
        self.clock.go()

    async def finish(self):
        """Ends the test now, with its report."""
        self.enough.set()
        self.session.note("enough")
        if self.clock.held and self.case.id != "AI-WATCH":
            await self.go()

    async def give(self):
        """The person plays; the AI only watches."""
        self.clock.hold()
        for _ in range(20):
            try:
                await self.session.act("hands", 4, who="person")
                break
            except Refused:  # a press is still on its way
                await asyncio.sleep(0.3)
        self.hands, self.told_state = "person", dict(self._facts())
        self.session.note("person_plays")

    # ---------------------------------------------------------------- what the person does

    def _happened(self, event: dict):
        """Every press of the person's, in the words the AI's own presses are kept in."""
        data, name = event.get("data") or {}, event["name"]
        if name == "frame_suspect":
            self._caught(data)
            return
        if name == "strip":  # every frame around a moment told of earlier
            self.strips[data["name"]] = data["frames"]
            return
        if name == "motion":
            if self.testing:
                self._moves_oddly(data)
            return
        if name in ("spot", "scanned", "fell"):
            if self.testing or self.rechecking is not None:
                self._scouted(name, data)
            return
        if self.hands != "person" or name not in ("press", "release", "typed"):
            return
        if name == "press":
            self.pressed = {
                "at": time.monotonic(),
                "xy": data["xy"],
                "on": self._under(data["xy"], data.get("hit") or ""),
            }
            return
        gap = time.monotonic() - getattr(self, "last_hand", time.monotonic())
        self.last_hand = time.monotonic()
        steps = [{"pause": round(min(8.0, gap), 1)}] if gap > 1.2 else []
        if name == "typed":
            steps.append({"key": {"key": data["key"], "ms": min(4000, max(60, data["ms"]))}})
            said = f"phím {data['key']}"
        elif self.pressed is None:
            return
        else:
            (x, y), (u, v), on, ms = self.pressed["xy"], data["xy"], self.pressed["on"], data["ms"]
            if abs(x - u) + abs(y - v) > 0.04:
                steps.append({"drag": {"from": [x, y], "to": [u, v], "ms": min(3000, max(80, ms))}})
                said = f"kéo {on and next(iter(on.values())) or ''}".strip()
            else:
                steps.append(
                    {
                        "hold" if ms > 600 and on else "tap": {**on, **({"ms": min(5000, ms)} if ms > 600 else {})}
                        if on
                        else {"at": [x, y]}
                    }
                )
                said = f"{'giữ' if ms > 600 else 'bấm'} {next(iter(on.values())) if on else 'màn hình'}"
            self.pressed = None
        self.whole += steps
        self.path += steps
        self.strokes.append((time.monotonic(), len(self.whole)))
        self.thoughts.append(
            {
                "n": len(self.thoughts) + 1,
                "why": "Bạn: " + said,
                "do": "",
                "effect": "",
                "ms": 0,
                "odd": "",
                "you": True,
            }
        )
        self.session.note("person", did=said)
        self.told_presses = getattr(self, "told_presses", 0) + 1

    def _under(self, xy, hit) -> dict:
        """The button or thing under a press, by the name a step can find it with again."""

        def inside(i, w, h):
            return i.get("xy") and abs(i["xy"][0] - xy[0]) <= w / 2 and abs(i["xy"][1] - xy[1]) <= h / 2

        for i in self.session.state.get("ui", []):
            if (
                not i["covered"]
                and inside(i, *(i.get("size") or (0.08, 0.05)))
                and (i["id"].split("#")[0] in hit or not hit)
            ):
                return {"ui": i["id"]}
        near = [o for o in self.session.state.get("objects", []) if o["in_view"] and o["id"].split("#")[0] in hit]
        return (
            {"object": min(near, key=lambda o: abs(o["xy"][0] - xy[0]) + abs(o["xy"][1] - xy[1]))["id"]} if near else {}
        )

    # ---------------------------------------------------------------- where the AI looks up

    async def _heed(self, n) -> bool:
        """Waits while the run is held, then does what was asked. True when the game may have changed under the AI's hands."""
        changed = False
        while self.clock.held and not self.enough.is_set():
            changed = True
            if self.hands == "owl" and not self.frozen and self._can("freeze"):
                self.frozen = True
                try:
                    await self.session.act("freeze", 3, on=True)
                except Refused:
                    self.frozen = False
            self.on_step("Bạn đang chơi, AI đứng nhìn" if self.hands == "person" else "Đang tạm dừng")
            try:
                await asyncio.wait_for(self.clock.going.wait(), 0.5)
            except asyncio.TimeoutError:
                pass
            self.session.check()
        if changed:
            self.frozen = False
        if self.enough.is_set() and self.testing:
            raise Enough
        while self.orders and self.mind is not None and self.mind.provider is not None:
            changed = True
            await self._obey(n, self.orders.pop(0))
        return changed

    async def _obey(self, n, text):
        self.on_step("AI đang đọc lời bạn")
        try:
            a = await self.mind.hear(
                self.profile,
                text,
                self.played[-1]["goal"] if self.played else "",
                dict(self._facts()),
                [m[2] for m in self._legal([]).values()],
                self._names(),
            )
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:  # not understood is still heard: the words go along with every next question
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
            a = {"kind": "hint", "say": "Tôi giữ câu này làm lưu ý khi chơi tiếp."}
        self.talk.append({"who": "owl", "text": a["say"], "at": now()})
        if a["kind"] != "task":
            self.hints = [*self.hints, text][-3:]
            return
        began = self.clock.now()
        m = {
            "goal": a["goal"] or text,
            "until": a["until"],
            "right": a["right"],
            "why": "Bạn yêu cầu lúc đang chạy",
            "asked": True,
        }
        reached, moves = await self._mission(n, m, 240)
        if self.testing:
            self.told.append({**m, "result": "tới đích" if reached else "chưa tới đích", "moves": moves})
        self.talk.append(
            {
                "who": "owl",
                "text": (
                    f"Đã làm xong sau {moves} thao tác." if reached else f"Tôi thử {moves} thao tác mà chưa tới được."
                )
                + (f" {m['found']}" if m.get("found") else ""),
                "at": now(),
            }
        )
        self.clock.forgive(self.clock.now() - began)  # what was asked for in between does not eat the test's own time

    # ---------------------------------------------------------------- time stands still while the AI thinks

    async def _still(self):
        """Before a question. Only where the game would run on: decided by the setting, or by having seen it happen."""
        if (
            self.frozen
            or not self._can("freeze")
            or not (self.freeze == "always" or self.freeze == "auto" and self.rushed >= 2)
        ):
            return
        try:
            self.frozen = (await self.session.act("freeze", 3, on=True))["status"] == "handled"
            self.froze += self.frozen
        except Refused:
            pass

    async def _flow(self):
        if self.frozen:
            self.frozen = False
            await self.session.act("freeze", 3, on=False)

    def _noticed(self, before: dict, seconds: float):
        """The game went on by itself while the AI was thinking. Twice, and from then on it waits for the AI."""
        if (
            not self.frozen
            and seconds > 1.5
            and any(before.get(k) != v for k, v in self._facts().items() if not k.startswith("text."))
        ):
            self.rushed += 1
