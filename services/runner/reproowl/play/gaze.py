"""
The tester's eyes on the picture itself: every frame while it plays, all around at every new spot of a 3D world, and the same way walked again
on screens of other shapes. What only a person can call wrong stays a question.
"""

import asyncio
import math
import re
import shutil
import unicodedata
from pathlib import Path

from reproowl.brain.mind import WRONG
from reproowl.core import findings
from reproowl.play import sight
from reproowl.play.player import PlayerLost, Refused
from reproowl.play.scout import Scout

SPOT, SPOTS, LOOKS = 4.0, 10, 8  # metres between two spots, spots a test, looks from each
# What a build can be shown on. Only the shape is real: notch, density and chip need the Device Simulator or the phone.
SHAPES = {
    "Điện thoại dài 20:9": 20 / 9,
    "Điện thoại ngắn 16:9": 16 / 9,
    "Máy tính bảng 4:3": 4 / 3,
    "Máy gập mở 1,1:1": 1.1,
}
STEPS = 14  # of the way walked on every shape
WORLD = {  # measured in the game's own world -> (headline, severity)
    "floating": ("Vật lơ lửng", "P2"),
    "pushed": ("Vật lún vào vật khác", "P2"),
    "surface": ("Bề mặt hỏng vật liệu", "P1"),
    "pose": ("Nhân vật đứng đơ ở tư thế gốc", "P2"),
    "inside": ("Người chơi nhìn xuyên vật thể", "P2"),
    "place": ("Vật có vị trí không hợp lệ", "P1"),
}
MOTION = {  # measured on a body from one frame to the next -> (headline, what)
    "jump": ("Nhân vật giật tư thế", "đổi tư thế {:.0f} độ chỉ trong một khung hình"),
    "shake": ("Nhân vật rung tại chỗ", "rung qua lại {:.1f} cm mỗi khung hình"),
    "twitch": ("Nhân vật quay giật qua lại", "giật qua lại {:.1f} độ mỗi khung hình"),
    "glide": ("Nhân vật trượt mà chân không bước", "trượt {:.1f} m mỗi giây trong khi cơ thể đứng yên"),
}
REAL = "Giống ngoài đời: có chỗ đỡ, không xuyên nhau, không thiếu bề mặt"


def plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return re.sub(r"[^a-z0-9]+", "-", "".join(c for c in text if not unicodedata.combining(c))).strip("-")


def frame_of(shape: str, viewport) -> tuple[int, int]:
    """Window size for a shape, standing or lying as the game itself is, small enough for a laptop's screen."""
    ratio = SHAPES[shape]
    if viewport and viewport[1] > viewport[0]:
        return round(860 / ratio), 860
    wide = min(1400, round(800 * ratio))
    return wide, round(wide / ratio)


class Gaze(Scout):
    def _begin_looking(self):
        self.spots, self.around, self.frames, self.ways = [], [], {}, {}
        self.gazed, self.began = 0.0, self.clock.now()
        self._begin_scouting()

    def _add(self, f):
        return self.found.setdefault(findings.ident(self.profile.id, f), f)

    # ---------------------------------------------------------------- every frame

    def _caught(self, data: dict):
        """At the moment it happens: where that was, and its pictures under a name of their own. A game opened again counts from one again."""
        kept = []
        self.caught = getattr(self, "caught", 0) + 1
        for file, when in zip(data.get("files") or [], ("before", "odd", "after")):
            try:
                kept.append(
                    Path(
                        shutil.copy(self.folder / Path(file).name, self.folder / f"flash-{self.caught:02d}-{when}.png")
                    ).name
                )
            except OSError:
                break
        data["files"] = kept
        self.fresh.append({**data, "label": self._label(), "path": list(self.whole)})

    def _flashes(self):
        """The plugin watches each frame. Here a picture that was there for one to three frames becomes a problem to look at."""
        new, self.fresh = self.fresh, []
        for e in new:
            label, files = e["label"], e["files"]
            f = self._add(
                findings.finding(
                    "look",
                    ["flash", label.split(" · ")[0]],
                    f"Hình chớp trong {e['frames']} khung hình",
                    "P2",
                    f"{e['changed'] * 100:.0f}% màn hình đổi rồi trở lại như cũ ngay, ở màn {label}",
                    {"screen": label, "frames": files, "strip": e.get("strip"), "times": 0},
                    {"path": e["path"], "label": label, "check": "flash"},
                    sure=False,
                    expected={"cần": "Không có hình lạ chớp lên rồi mất"},
                    shot=files[1] if len(files) > 1 else None,
                )
            )
            f["spot"]["times"] = f["spot"].get("times", 0) + 1

    def _moves_oddly(self, data: dict):
        if data.get("kind") not in MOTION or data["kind"] == "glide" and 0 < (data.get("distance") or 0) < 1.2:
            return  # the camera sits inside that body: the player's own, in first person, whose legs nobody sees
        (title, what), label, thing = (
            MOTION[data["kind"]],
            self._label(),
            re.sub(r"\(Clone\)|\s\(\d+\)", "", data["object"]),
        )
        f = self._add(
            findings.finding(
                "look",
                ["motion", data["kind"], thing],
                f"{title}: {thing.split('/')[-1]}",
                "P2",
                f"{what.format(data['much'])}, ở màn {label}",
                {
                    "object": thing,
                    "screen": label,
                    "rect": data.get("rect"),
                    "distance": round(data.get("distance") or 0, 1),
                    "strip": data.get("strip"),
                    "times": 0,
                },
                {"path": list(self.whole), "label": label, "check": "motion", "kind": data["kind"], "object": thing},
                sure=False,
                expected={"cần": "Chuyển động liền mạch, người di chuyển thì chân phải bước"},
            )
        )
        f["spot"]["times"] += 1

    async def _bind_strips(self):
        """The frames around a moment arrive a little after the moment. Before anything is written down, each problem gets its own."""

        def waiting():
            return [
                f
                for f in self.found.values()
                if isinstance(f["spot"].get("strip"), str) and f["spot"]["strip"] not in self.strips
            ]

        if waiting() and self.session and not self.session.lost:
            await self._settle(1.0)
        for f in self.found.values():
            if isinstance(name := f["spot"].get("strip"), str) or name is None:
                frames = self.strips.get(name)
                f["spot"].pop("strip", None)
                if frames:
                    f["spot"]["strip"] = frames
                    f["shot"] = f["shot"] or min(frames, key=lambda x: abs(x["ms"]))["file"]

    # ---------------------------------------------------------------- all around

    def _pose(self) -> dict | None:
        return (
            self.session.state.get("player")
            if (self.session.state.get("player") or {}).get("yaw") is not None
            and self._facts().get("input_ready", True)
            else None
        )

    async def _gaze(self):
        """In a 3D world a new spot is a new picture in every direction."""
        if self.testing and self._can("ghost"):
            await self._scout()
            return
        if not self.testing or "look" not in self.checks or len(self.spots) >= SPOTS or not (pose := self._pose()):
            return
        at = [self._facts().get("scene"), *pose["pos"]]
        if any(s[0] == at[0] and math.dist(s[1:], at[1:]) < SPOT for s in self.spots):
            return
        began = self.clock.now()
        if len(self.spots) > 1 and self.gazed > 0.3 * (began - self.began):
            return  # looking is not all there is to do
        self.spots.append(at)
        k, label, shots, names, holds, odd = len(self.spots), self._label(), [], [], [], {}
        self.on_step(f"Nhìn quanh chỗ {k}")
        x, y, z = pose["pos"]
        for n in range(LOOKS):
            turn = 2 * math.pi * n / LOOKS
            to = [round(x + 6 * math.sin(turn), 2), round(y + 1.5, 2), round(z + 6 * math.cos(turn), 2)]
            try:
                await self.session.act("look_at", 6, point=to)
                shot = await self._photo(f"around-{k:02d}-{n}")
                world = (await self.session.act("world", 5)).get("data") or {} if self._can("world") else {}
            except Refused:
                break  # the game took the view away
            if not shot:
                break
            shots.append(shot)
            way = [*self.whole, {"look_at": {"point": to}}]
            names.append(
                [s["name"] for s in world.get("seen") or []]
                or [
                    o["title"] or o["id"]
                    for o in self.session.state.get("objects", [])
                    if o.get("in_view") and o.get("distance", 99) < 12
                ]
            )
            holds.append([[*s["rect"], s["held"]] for s in world.get("seen") or [] if "held" in s])
            for f in world.get("findings") or []:
                if f["kind"] in WORLD:
                    odd.setdefault((f["kind"], re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"])), (f, shot, way))
            await self._plain(shot, label, way)
        for (kind, thing), (f, shot, way) in odd.items():
            title, severity = WORLD[kind]
            self._add(
                findings.finding(
                    "look",
                    ["world", kind, thing],
                    f"{title}: {thing.split('/')[-1]}",
                    severity,
                    f["what"],
                    {"object": thing, "screen": label, "rect": f["rect"], "distance": round(f["distance"], 1)},
                    {"path": way, "label": label, "check": "world", "kind": kind, "object": thing},
                    sure=bool(f["sure"]),
                    expected={"cần": REAL},
                    shot=shot,
                )
            )
        self.gazed += self.clock.now() - began
        self.dead["since"] += self.clock.now() - began  # looking about is no sign of being stuck
        if shots:
            self.around.append({"label": label, "pos": [round(v, 1) for v in pose["pos"]], "shots": shots})
            if len(shots) > 3 and self._thinks() and self.mind.provider.sharp:
                self.back.append(
                    asyncio.create_task(self._ponder(k, label, shots, names, list(self.whole), holds=holds))
                )

    async def _plain(self, shot, label, way):
        """What a picture shows by itself. An empty one may be a fade, so it has to be empty twice."""
        try:
            faults = await asyncio.to_thread(sight.faults, self.folder / shot)
            if faults and faults[0]["check"] == "blank":
                await self._settle(1.5)
                again = await self._photo("blank")
                faults = await asyncio.to_thread(sight.faults, self.folder / again) if again else []
        except OSError:
            return
        for f in faults:
            self._add(
                findings.finding(
                    "look",
                    [f["check"], label],
                    f["title"],
                    f["severity"],
                    f"{f['what']}, ở màn {label}",
                    {"screen": label, "rect": f["rect"]},
                    {"path": way, "label": label, "check": f["check"]},
                    sure=False,
                    expected={"cần": "Mọi thứ được vẽ đúng vật liệu"},
                    shot=shot,
                )
            )

    async def _ponder(self, k, label, shots, names, path, eye=None, holds=()):
        """Would this be so in a real place? Every picture by itself, then each doubt again from close up, with the things in it by name."""
        self.eyes["asked"] += 1
        self.queue.append((label, eye, shots, names, path, holds))
        async with self.eyes_gate:
            # Rarely is there time for all of them. What is furthest from every spot already looked at shows the most that is new.
            far = lambda q: min((math.dist(q[1], e) for l, e in self.eyed if l == q[0]), default=1e6) if q[1] else 1e6
            label, eye, shots, names, path, holds = best = max(self.queue, key=far)
            self.queue.remove(best)
            if eye:
                self.eyed.append((label, eye))
            self.eyes["now"] += 1
            try:
                await asyncio.gather(
                    *(
                        self._pondered(
                            n,
                            label,
                            shot,
                            names[n] if n < len(names) else [],
                            path,
                            eye,
                            holds[n] if n < len(holds) else [],
                        )
                        for n, shot in enumerate(shots)
                    )
                )
                self.looks += 1
            finally:
                self.eyes["now"] -= 1
                self.eyes["done"] += 1

    async def _pondered(self, n, label, shot, names, path, eye, holds=()):
        file = self.folder / shot
        try:
            for q in await self.mind.unreal(self.profile, await asyncio.to_thread(sight.parts, file), names):
                sure = await self.mind.doubted(
                    self.profile, await asyncio.to_thread(sight.close_up, file, q["box"]), names
                )
                if sure is None:
                    continue
                if sure["fault"] == "in the air" and sight.held(
                    q["box"], holds
                ):  # eyes misjudge this one most; the game's own world knows what touches what
                    self.session.note("held", thing=sure["thing"], shot=shot, box=[round(v, 3) for v in q["box"]])
                    self.eyes["held"] = self.eyes.get("held", 0) + 1
                    continue
                title, (x1, y1, x2, y2) = f"{sure['thing']}: {WRONG[sure['fault']]}", q["box"]
                self._add(
                    findings.finding(
                        "look",
                        ["unreal", label, sure["fault"], re.sub(r"\W+", " ", sure["thing"].lower())[:50]],
                        title,
                        "P2",
                        f"{sure['place']}. {q['what']}",
                        {
                            "screen": label,
                            "rect": [round(v, 3) for v in (x1, y1, x2 - x1, y2 - y1)],
                            "votes": sure["votes"],
                            **({"at": eye} if eye else {}),
                        },
                        {
                            "path": path,
                            "label": label,
                            "check": "look",
                            "question": f"{title} ({sure['place']})",
                            **({"eye": eye, "look": n} if eye else {}),
                        },
                        sure=False,
                        expected={"cần": sure["usual"]},
                        shot=shot,
                    )
                )
                self.eyes["kept"] += 1
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])

    # ---------------------------------------------------------------- screens of other shapes

    async def _reshape(self):
        """
        A build has no Device Simulator, so it is opened again in a window of each shape and walked the same way. The first shape is the
        one the way was found on: what could be pressed there and cannot be pressed here is a fault of the layout.
        """
        way = max((w for w in self.ways.values() if len(w) <= STEPS), key=len, default=[])
        viewport, known = self.session.state.get("viewport") or self.session.hello.get("viewport"), {}
        home = (
            min(SHAPES, key=lambda s: abs(SHAPES[s] - max(viewport) / min(viewport)))
            if viewport
            else next(iter(SHAPES))
        )
        for shape in [home, *(s for s in SHAPES if s != home)]:
            self.on_step(f"Mở lại trên {shape}")
            self.window, stop = frame_of(shape, viewport), ""
            self.frames[shape] = list(self.window)
            try:
                await self._relaunch(0, {})
                await self._open_up()
                for k in range(len(way) + 1):
                    if k:
                        kind, body = next(iter(way[k - 1].items()))
                        try:
                            await getattr(self, "_" + kind)(
                                0, dict(body, timeout=6) if isinstance(body, dict) else {"_": body}
                            )
                        except Exception as e:
                            if isinstance(e, PlayerLost):
                                raise
                            stop = str(e)
                        await self._settle(1.0)
                    if stop:
                        break
                    await self._shape_seen(shape, k, known, way)
                if stop and shape != home and known.get(k):
                    self._lost_button(shape, k, way, stop)
                if (
                    stop and shape == home
                ):  # not even here: the game takes another turn each time, so there is nothing to compare
                    way = way[: k - 1]
            except PlayerLost as e:
                if not await self._fell(e):
                    raise
        self.window = None

    async def _open_up(self):
        """Until the first screen has something to press."""
        for _ in range(20):
            if any(i["interactable"] and not i["covered"] for i in self.session.state.get("ui", [])):
                break
            await self._settle(1.0)
        await self._settle(1.2)

    async def _shape_seen(self, shape, k, known, way):
        here, label = self._place(), self._label()
        old = known.get(k)
        if k and here == self.last_place:
            if old is None:
                known[k] = {**known[k - 1], "quiet": True}
            return  # the step led nowhere new
        self.last_place = here
        if (shape, here) in self.met:  # back on a screen this shape has shown already
            known.setdefault(k, {"place": here, "ui": set(), "label": label, "quiet": True})
            return
        self.met.add((shape, here))
        shot = await self._photo(f"shape-{k:02d}-{plain(shape)}")
        audit = (await self.session.act("audit", 5)).get("data") or {} if self._can("audit") else {}
        faults = [
            f for f in audit.get("findings") or [] if f["kind"] in findings.UI and f["kind"] != "small"
        ] or self._outside()  # how large a finger is on a window says nothing
        ui = {i["id"] for i in self.session.state.get("ui", []) if i["interactable"] and not i["covered"]}
        self.swept.append(
            {
                "screen": label,
                "scene": self._facts().get("scene"),
                "device": shape,
                "shot": shot,
                "places": audit.get("places"),
                "size": list(self.window),
                "safe": None,
                "measured": bool(audit),
                "faults": [
                    {**{x: f[x] for x in ("kind", "object", "what", "rect")}, "text": f.get("text") or ""}
                    for f in faults[:20]
                ],
            }
        )
        for f in faults:
            entry = self.shaped.setdefault(
                (f["kind"], re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"])),
                {"text": f.get("text") or "", "devices": {}, "at": (way[:k], here, label)},
            )
            entry["devices"][shape] = (f["what"], f["rect"], shot)
        if old is None:
            known[k] = {"place": here, "ui": ui, "label": label}
        elif not old.get("quiet") and old["label"] == label and old["ui"] - ui and ui:
            for name in sorted(old["ui"] - ui)[:4]:
                self._gone(shape, name, label, way[:k], here, shot)

    def _outside(self) -> list[dict]:
        """For a plugin too old to measure the layout: a button's own box against the edge."""
        result = []
        for i in self.session.state.get("ui", []):
            (x, y), (w, h) = i["xy"], i.get("size") or (0, 0)
            box = [x - w / 2, y - h / 2, w, h]
            out = (
                1
                - max(0, min(1, x + w / 2) - max(0, x - w / 2))
                * max(0, min(1, y + h / 2) - max(0, y - h / 2))
                / (w * h)
                if w * h > 0
                else 0
            )
            if out > 0.05 and i["interactable"] and not (w > 0.9 and h > 0.9):
                result.append(
                    {
                        "kind": "cut",
                        "object": i["id"],
                        "what": f"{out * 100:.0f}% nằm ngoài màn hình",
                        "rect": box,
                        "text": i["text"],
                    }
                )
        return result

    def _gone(self, shape, name, label, path, place, shot):
        entry = self.missing.setdefault((name, label), {"shapes": [], "path": path, "place": place, "shot": shot})
        entry["shapes"].append(shape)

    def _lost_button(self, shape, k, way, why):
        kind, body = next(iter(way[k - 1].items()))
        name = body.get("ui") if isinstance(body, dict) else None
        if name and (name, self._label()) not in self.missing:
            self._gone(shape, name, self._label(), way[: k - 1], self._place(), None)
        self.session.note("shape", shape=shape, stuck=why)

    async def _shapes_too(self, body):
        """Only a build is opened again; the Editor changes phones by itself."""
        if (
            not body.get("shapes")
            or self.session is None
            or self.session.process is None
            or self.enough.is_set()
            or getattr(self, "crashes", 0)
            or self.session.lost
        ):
            return
        try:
            await self._on_shapes()
        except Exception as e:  # the test itself is over and must not be lost
            self.session.note("shape", error=f"{type(e).__name__}: {e}"[:200])

    async def _on_shapes(self):
        self.shaped, self.missing, self.met = {}, {}, set()
        try:
            await self._reshape()
        finally:
            self.window = None
            for key, s in self.shaped.items():
                path, place, label = s.pop("at")
                for f in findings.of_layout({key: s}, path, place, label):
                    f["recipe"] |= {"size": self.frames[f["recipe"]["device"]], "place": None}
                    self._add(f)
            for (name, label), m in self.missing.items():
                self._add(
                    findings.finding(
                        "ui",
                        ["gone", name, label],
                        f"Nút không bấm được trên một số màn hình: {name}",
                        "P1",
                        f"mất hoặc bị che trên {', '.join(m['shapes'])}, ở màn {label}",
                        {"object": name, "screen": label, "devices": m["shapes"]},
                        {
                            "path": m["path"],
                            "label": label,
                            "check": "gone",
                            "ui": name,
                            "device": m["shapes"][0],
                            "size": self.frames[m["shapes"][0]],
                        },
                        sure=False,
                        expected={"cần": "Nút có ở máy này thì cũng bấm được ở máy khác"},
                        shot=m["shot"],
                    )
                )
            self.told.append(
                {
                    "goal": f"Soi trên {len(SHAPES)} dáng màn hình",
                    "why": "Mở lại bản build theo từng dáng rồi đi lại cùng một đường. Tai thỏ và cỡ ngón tay chỉ đo được trong Unity Editor.",
                    "result": f"{len({x['screen'] for x in self.swept if x['device'] in SHAPES})} màn",
                    "moves": 0,
                }
            )

    # ---------------------------------------------------------------- one problem again

    async def _look_again(self, r) -> tuple[bool | None, str, str | None]:
        check = r["check"]
        if check == "flash":
            before = self.flashes_so_far()
            await self._settle(12.0)
            n = self.flashes_so_far() - before + (before if r.get("path") else 0)
            self.moment = next(
                (e["data"].get("strip") for s in self.sessions for e in s.events if e["name"] == "frame_suspect"), None
            )
            return (
                n > 0,
                f"{n} lần chớp" if n else "không chớp trong lúc đi lại và 12 giây sau",
                await self._photo("recheck"),
            )
        if check == "motion":
            if not self._can("motion"):
                return None, "plugin trong bản này chưa theo dõi được chuyển động", await self._photo("recheck")
            for _ in range(24):
                hit = next(
                    (
                        e["data"]
                        for s in self.sessions
                        for e in s.events
                        if e["name"] == "motion"
                        and e["data"]["kind"] == r["kind"]
                        and re.sub(r"\(Clone\)|\s\(\d+\)", "", e["data"]["object"]) == r["object"]
                    ),
                    None,
                )
                if hit:
                    self.moment = hit.get("strip")
                    return True, MOTION[r["kind"]][1].format(hit["much"]), await self._photo("recheck")
                await self._settle(0.5)
            return False, "không thấy trong lúc đi lại và 12 giây sau", await self._photo("recheck")
        shot = await self._photo("recheck")
        if check == "gone":
            ok = self._ui({"ui": r["ui"]}) is not None
            return not ok, "bấm được" if ok else "vẫn không bấm được", shot
        if r.get("eye") and check in ("world", "pink"):
            again = await self._look_again_from(r["eye"])
            if again is None:
                return None, "chưa soi lại được chỗ này", shot
            if check == "world":
                hit = next(
                    (
                        f
                        for f in again.get("findings") or []
                        if f["kind"] == r["kind"] and re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"]) == r["object"]
                    ),
                    None,
                )
                return hit is not None, hit["what"] if hit else "không còn", again["files"][hit["look"] if hit else 0]
            for file in again["files"]:
                if any(f["check"] == "pink" for f in await asyncio.to_thread(sight.faults, self.folder / file)):
                    return True, "vẫn còn mảng hồng", file
            return False, "không còn", again["files"][0]
        if check == "world":
            if not self._can("world"):
                return None, "plugin trong bản này chưa đo được", shot
            data = (await self.session.act("world", 5)).get("data") or {}
            hit = next(
                (
                    f
                    for f in data.get("findings") or []
                    if f["kind"] == r["kind"] and re.sub(r"\(Clone\)|\s\(\d+\)", "", f["object"]) == r["object"]
                ),
                None,
            )
            return hit is not None, hit["what"] if hit else "không còn", shot
        hit = (
            next((f for f in await asyncio.to_thread(sight.faults, self.folder / shot) if f["check"] == check), None)
            if shot
            else None
        )
        return (None if not shot else hit is not None), hit["what"] if hit else "không còn", shot

    def flashes_so_far(self) -> int:
        return sum(e["name"] == "frame_suspect" for s in self.sessions for e in s.events)
