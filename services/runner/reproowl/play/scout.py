"""
Everything that goes on at once in one open game. The player walks, a second camera goes through every place that can be reached and looks all
round, several AI eyes go over those pictures, and the numbers are watched. None of them waits for another, and each says how far it is.
"""

import asyncio
import math
import re

from reproowl.core import findings
from reproowl.play import sight
from reproowl.play.player import PlayerLost, Refused

PLACES = 60  # places looked round from in one level
LOOKS = 6
STRIDE = 7000  # ms of walking before the player looks up again
LAST = 75.0  # seconds given to pictures still being looked at when the play is over


class Scout:
    def _begin_scouting(self):
        self.levels, self.steered = {}, None  # scene -> what is known of it; which session knows how to walk
        self.eyes = {"asked": 0, "done": 0, "now": 0, "kept": 0}
        self.eyes_gate = asyncio.Semaphore(
            max(1, (getattr(self.mind.provider, "slots", 2) - 1) // 2 if self._thinks() else 1)
        )  # each spot is many questions at once; more spots than this only wait in line
        self.queue, self.eyed = [], []  # spots waiting for the AI's eyes, and where they have been
        self.shots_taken, self.mishaps, self.walked_on = 0, [], ""

    def _level(self) -> dict | None:
        return self.levels.get(self._facts().get("scene"))

    def _walks(self) -> bool:
        """The player has a body and it is known how to move it."""
        lv = self._level()
        return bool(lv and lv["walk"] and self.steered is self.session and self._pose())

    # ---------------------------------------------------------------- a new level

    async def _scout(self):
        """Once per level: how the player walks, where one can get to, and off goes the second camera."""
        if not self._can("ghost") or not (pose := self._pose()):
            return
        scene, now = self._facts().get("scene"), self.clock.now()
        lv = self.levels.setdefault(
            scene,
            {
                "scene": scene,
                "label": self._label(),
                "tries": 0,
                "again": 0.0,
                "walk": False,
                "cells": 0,
                "walked": 0,
                "behind": 0,
                "map": [],
                "spots": 0,
                "seen": 0,
                "stops": [],
                "state": "new",
                "path": list(self.whole),
                "at": pose["pos"],
            },
        )
        if self.steered is self.session and lv["state"] != "new" or lv["tries"] >= 3 or now < lv["again"]:
            return
        lv["tries"] += 1
        lv["again"] = now + 6
        first = lv["state"] == "new"
        self.on_step("Đang tìm hiểu cách di chuyển" if first else "Đang đi lại từ đầu")
        try:
            lv["walk"] = await self._learn_to_walk()
            result = await self.session.act("scan", 20, spots=PLACES if first and "look" in self.checks else 0)
        except Refused as e:
            self.session.note("scout", refused=str(e))
            return
        data = result.get("data") or {}
        if result["status"] != "handled":
            return
        self.dead["since"] = self.clock.now()
        if first:
            lv |= {
                "cells": data.get("cells") or 0,
                "map": data.get("map") or [],
                "spots": data.get("spots") or 0,
                "left_out": data.get("left_out") or 0,
                "state": "looking" if data.get("spots") else "done",
            }
        if lv["walk"] or lv["tries"] >= 3:
            self.steered = self.session
            lv["tries"] = 0

    async def _learn_to_walk(self) -> bool:
        r = await self.session.act("learn", 14)
        self.session.note("steering", **(r.get("data") or {}))
        return r["status"] == "handled"

    async def _map_again(self) -> bool:
        """Back in a level left before: the map of where one can walk went with the player's old body."""
        try:
            return (await self.session.act("scan", 20, spots=0))["status"] == "handled"
        except Refused:
            return False

    async def _ready_to_walk(self):
        """For a way walked again on a freshly opened game: it has to find its feet first."""
        if self._can("ghost") and self.steered is not self.session and self._pose():
            try:
                await self._learn_to_walk()
                await self.session.act("scan", 20, spots=0)
                self.steered = self.session
            except Refused:
                pass

    # ---------------------------------------------------------------- walking

    async def _roam_on(self) -> bool:
        """Some seconds of walking to where the player has not been. False when there is nowhere left to go."""
        lv, stood = self._level(), self._stands()
        r = await self.session.act("roam", STRIDE / 1000 + 4, ms=STRIDE)
        data = r.get("data") or {}
        if data.get("cells"):
            lv |= {"cells": data["cells"], "walked": data["walked"], "behind": data["behind_doors"], "map": data["map"]}
        there = self._stands()
        if math.dist(stood, there) > 0.5:
            self._stood_at(there)
        open_ = max(1, lv["cells"] - lv["behind"])
        self.walked_on = (
            f"walked on, {min(100, round(100 * lv['walked'] / open_))}% of what can be reached here has been walked"
        )
        if r.get("note") in ("all_walked", "stuck") or r["status"] != "handled":
            lv["walked_out"] = lv.get("walked_out", 0) + (2 if r.get("note") == "all_walked" else 1)
        return lv.get("walked_out", 0) < 2

    def _stood_at(self, pos):
        """Where a free walk ended is the step that leads there again."""
        step = {"walk_to": {"point": [round(v, 2) for v in pos], "distance": 0.8}}
        for path in (self.whole, self.path):
            if path and "walk_to" in path[-1] and path[-1]["walk_to"].get("point"):
                path[-1] = step
            else:
                path.append(step)

    # ---------------------------------------------------------------- what the second camera brings

    def _scouted(self, name: str, data: dict):
        if self.rechecking is not None:
            if name == "spot":
                self.rechecking.append(data)
            return
        lv = self._level() or next(iter(reversed(self.levels.values())), None)
        if name == "fell":
            where = ", ".join(f"{v:.0f}" for v in data["at"])
            self._add(
                findings.finding(
                    "logic",
                    ["fell", self._facts().get("scene")],
                    "Nhân vật rơi xuyên sàn",
                    "P1",
                    f"rơi xuống {data['at'][1]:.0f} m, dưới mặt sàn thấp nhất {data['floor']:.0f} m, tại ({where})",
                    {"screen": self._label()},
                    {
                        "path": list(self.whole),
                        "label": self._label(),
                        "check": "logic",
                        "question": "Nhân vật rơi xuyên sàn",
                    },
                    sure=True,
                    expected={"cần": "Người chơi luôn đứng trên mặt sàn"},
                )
            )
            return
        if lv is None:
            return
        if name == "scanned":
            lv["state"] = "done"
            return
        lv["seen"] = max(lv["seen"], data["n"])
        lv["stops"].append([round(v, 1) for v in data["at"]])
        self.shots_taken += len(data["files"])
        at, label, shots = [round(v, 2) for v in data["at"]], lv["scene"], data["files"]
        self.around.append({"label": label, "pos": [round(v, 1) for v in at], "shots": shots})
        for f in data.get("findings") or []:
            self._out_of_place(f, at, label, shots[f["look"]], lv["path"])
        self.back.append(
            asyncio.create_task(
                self._stop_seen(
                    data["n"], at, label, shots, data.get("seen") or [], lv["path"], data.get("holds") or []
                )
            )
        )

    def _out_of_place(self, f, at, label, shot, path):
        from reproowl.play.gaze import REAL, WORLD

        if f["kind"] not in WORLD:
            return
        thing, (title, severity) = re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"]), WORLD[f["kind"]]
        g = self._add(
            findings.finding(
                "look",
                ["world", f["kind"], thing],
                f"{title}: {thing.split('/')[-1]}",
                severity,
                f["what"],
                {"object": thing, "screen": label, "rect": f["rect"], "distance": round(f["distance"], 1), "at": at},
                {"path": path, "label": label, "check": "world", "kind": f["kind"], "object": thing, "eye": at},
                sure=bool(f["sure"]),
                expected={"cần": REAL},
                shot=shot,
            )
        )
        if g["spot"].get("distance", 99) > f["distance"] and f["rect"]:  # the closer look is the better picture
            g["shot"] = shot
            g["spot"] |= {"rect": f["rect"], "distance": round(f["distance"], 1), "at": at}
            g["recipe"]["eye"] = at

    async def _stop_seen(self, n, at, label, shots, names, path, holds=()):
        for _ in range(20):  # the game says it has looked a moment before the last picture is on the disk
            if all((self.folder / s).is_file() for s in shots):
                break
            await asyncio.sleep(0.1)
        for shot in shots:
            try:
                for f in await asyncio.to_thread(sight.faults, self.folder / shot):
                    if f["check"] == "pink":  # a dark corner is no fault
                        self._add(
                            findings.finding(
                                "look",
                                ["pink", label],
                                f["title"],
                                f["severity"],
                                f"{f['what']}, ở màn {label}",
                                {"screen": label, "rect": f["rect"], "at": at},
                                {"path": path, "label": label, "check": "pink", "eye": at},
                                sure=False,
                                expected={"cần": "Mọi thứ được vẽ đúng vật liệu"},
                                shot=shot,
                            )
                        )
            except OSError:
                continue
        if self._thinks() and self.mind.provider.sharp:
            await self._ponder(n, label, shots, names, path, at, holds)

    def lanes(self) -> list[dict]:
        """One line for each thing going on, for whoever watches."""
        if not self.testing or self.session is None:
            return []
        lv, waiting = (
            self._level() or next(iter(reversed(self.levels.values())), None),
            self.eyes["asked"] - self.eyes["done"] - self.eyes["now"],
        )
        logs = sum(l["level"] in ("exception", "error", "assert") for s in self.sessions for l in s.logs)
        perf = self.session.perf[-1] if self.session.perf else None
        out = [
            {
                "id": "player",
                "name": "Người chơi",
                "doing": self.lane_player(),
                "done": sum(p["moves"] for p in self.played),
                "unit": "thao tác",
                "on": True,
            }
        ]
        if lv and lv["spots"]:
            out.append(
                {
                    "id": "ghost",
                    "name": "Camera trinh sát",
                    "doing": "Đang bay qua từng chỗ, chụp quanh"
                    if lv["state"] == "looking"
                    else "Đã soi hết các chỗ tới được",
                    "done": lv["seen"],
                    "of": lv["spots"],
                    "unit": "chỗ",
                    "more": f"{self.shots_taken} ảnh",
                    "on": lv["state"] == "looking",
                }
            )
        if self.eyes["asked"]:
            out.append(
                {
                    "id": "eyes",
                    "name": "Mắt AI",
                    "doing": f"{self.eyes['now']} AI đang soi cùng lúc" + (f", {waiting} chờ" if waiting > 0 else "")
                    if self.eyes["now"]
                    else "Đã soi xong ảnh hiện có",
                    "done": self.eyes["done"],
                    "of": self.eyes["asked"],
                    "unit": "tấm",
                    "more": f"giữ {self.eyes['kept']} nghi ngờ" if self.eyes["kept"] else "",
                    "on": self.eyes["now"] > 0,
                }
            )
        if self.swept:
            out.append(
                {
                    "id": "layout",
                    "name": "Giao diện",
                    "doing": f"Đo trên {len({x['device'] for x in self.swept})} máy",
                    "done": len(self.swept),
                    "unit": "ảnh",
                    "on": False,
                }
            )
        out.append(
            {
                "id": "watch",
                "name": "Console và tốc độ",
                "doing": (f"{perf['p50']:.0f} ms mỗi khung" if perf else "Đang đo")
                + (f", {logs} dòng lỗi" if logs else ", không có lỗi"),
                "done": sum(p["frames"] for s in self.sessions for p in s.perf),
                "unit": "khung hình",
                "on": True,
            }
        )
        return out

    def watched(self) -> dict:
        """For the live view: what goes on at once, the level from above, and the newest pictures."""
        lv, pose = (
            (self._level() if self.session else None) if self.testing else None,
            self._pose() if self.session else None,
        )
        dots = (
            [
                {"at": [f["spot"]["at"][0], f["spot"]["at"][2]], "title": f["title"], "severity": f["severity"]}
                for f in self.found.values()
                if f["spot"].get("at") and lv and f["spot"].get("screen") == lv["scene"]
            ]
            if lv
            else []
        )
        level = (
            {
                "scene": lv["scene"],
                "map": lv["map"],
                "stops": [[a[0], a[2]] for a in lv["stops"]],
                "me": [pose["pos"][0], pose["pos"][2]] if pose else None,
                "dots": dots,
                "cells": lv["cells"],
                "walked": lv["walked"],
                "behind": lv["behind"],
            }
            if lv and lv["map"]
            else None
        )
        wall = (
            [
                f"/files/{self.folder.relative_to(self.folder.parents[1])}/{s}"
                for stop in self.around[-3:]
                for s in stop["shots"]
            ]
            if self.testing
            else []
        )
        return {"lanes": self.lanes(), "level": level, "wall": wall}

    def lane_player(self) -> str:
        lv = self._level()
        said = self.thoughts[-1]["why"] if self.thoughts else "Đang vào game"
        if lv and lv["cells"]:
            said += f". Đã đi {min(100, round(100 * lv['walked'] / max(1, lv['cells'] - lv['behind'])))}% khu vực"
        return said

    async def _look_again_from(self, eye) -> dict | None:
        """The same spot through the same second camera; no walking needed."""
        if not self._can("ghost") or not self._pose():
            return None
        self.rechecking = []
        try:
            await self.session.act("scan", 10, point=eye)
            for _ in range(40):
                if self.rechecking:
                    return self.rechecking[0]
                await self._settle(0.3)
        except (Refused, PlayerLost):
            return None
        finally:
            self.rechecking = None
        return None

    async def _last_looks(self):
        """The play is over; what the eyes are still looking at gets a while, all together. What is left then was not looked at, and is said so."""
        loop = asyncio.get_running_loop()
        end = loop.time() + LAST
        looking = lambda: (
            self._can("ghost")
            and not self.session.lost
            and any(lv["state"] == "looking" for lv in self.levels.values() if lv is self._level())
        )
        while loop.time() < end and ((todo := {t for t in self.back if not t.done()}) or looking()):
            self.on_step(f"AI đang soi nốt {len(todo)} chỗ" if todo else "Camera đang chụp nốt")
            await (asyncio.wait(todo, timeout=1.0) if todo else asyncio.sleep(0.5))
        todo = {t for t in self.back if not t.done()}
        for t in todo:
            t.cancel()
        await asyncio.gather(*todo, return_exceptions=True)
        for t in self.back:
            if t.done() and not t.cancelled() and t.exception():
                self.session.note("think", error=str(t.exception())[:200])
        self.unlooked = len(todo)
