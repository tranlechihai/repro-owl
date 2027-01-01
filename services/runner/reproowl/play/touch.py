"""
Plays a finished build on a phone, from outside: looks at the screen, presses, films every frame. The game carries no plugin, so everything known
comes from its file, its pictures and its log. Works out by itself what the game is, what to try, and what is wrong.
Fits where a Play fits, so queue, reports, reproducing and the live view are the same.
"""

import asyncio
import json
import re
import shutil
import time
from pathlib import Path

from reproowl.brain import library, playbook
from reproowl.brain import touchmind as ask
from reproowl.brain.mind import WRONG
from reproowl.core import findings, verdict
from reproowl.core.clock import Clock
from reproowl.core.store import now
from reproowl.play import film, sight
from reproowl.play.engine import Outcome
from reproowl.targets import device
from reproowl.targets.device import OWN, DeviceGone

COMMAND = "phone"
TURNS = 34  # moves given to one mission
REEL = 25  # seconds of film looked through at a time
VIEWS = 8  # views of a 3D world held against real life in one test
STILL = 0.1  # of the picture may move in a game that has finished opening
GLITCH = re.compile(
    r"#00 .*(vulkan\.ranchu|gfxstream|_emulation\.so|_enc\.so)"
)  # died inside the emulator's own driver
ROUNDS = 6  # tries at a game of reflex in one mission; the shop and the settings want their turn too
DEAD = 3  # presses without any answer before a button is suspected
FINGER = 44  # points
CONTRAST = 3.0  # between letters and what is behind them, for large text
# Unity itself looks for asset packs on every start and writes an error when a game has none.
TROUBLE = re.compile(
    r"^(?:E/Unity\s*\(\s*\d+\):\s*)?(?!.*(?:Shader warmup|libc\+\+|ClassNotFoundException.*assetpacks\.AssetPackManager))((?:[A-Za-z_.]+)?(?:Exception|AssertionException)\b:? ?.*)$"
)
LIFE = 40  # moves since the install that are walked again to see whether something is lost
SHAPES = {"small": "điện thoại nhỏ", "ipad": "iPad", "tall": "điện thoại dài", "tablet": "máy tính bảng"}


class Crashed(Exception):
    pass


def direct(path: list) -> list:
    """The way without its detours: what lies between two visits to the same screen is left out."""
    out = []
    for s in path:
        if s.get("on"):
            k = next((k for k, o in enumerate(out) if o.get("on") == s["on"]), None)
            if k is not None:
                del out[k:]
        out.append(s)
    return out


class Seat:
    """What the live view asks a session for."""

    def __init__(self, folder: Path):
        self.folder, self.state, self.facts, self.perf, self.heard, self.lost = (
            folder,
            {},
            {},
            [],
            time.monotonic(),
            None,
        )
        self.hello = {}
        self.journal = open(folder / "events.jsonl", "a", encoding="utf-8")

    def note(self, kind, **data):
        if not self.journal.closed:
            self.journal.write(
                json.dumps({"at": round(time.time(), 3), "kind": kind, **data}, ensure_ascii=False, default=str) + "\n"
            )
            self.journal.flush()


class TouchPlay:
    def __init__(
        self,
        profile,
        case,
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
        self.profile, self.case, self.build, self.folder, self.mind, self.on_step, self.store, self.clock = (
            profile,
            case,
            build,
            folder,
            mind,
            on_step or (lambda t: None),
            store,
            clock or Clock(),
        )
        self.about = json.loads((Path(build["command"][1]).parent / "about.json").read_text("utf-8"))
        self.session, self.phone, self.out = None, None, Outcome()
        self.thoughts, self.found, self.talk, self.orders, self.told, self.swept, self.whole = (
            [],
            {},
            [],
            [],
            [],
            [],
            [],
        )
        self.testing, self.hands, self.frozen, self.froze, self.places_swept, self.looks = (
            True,
            "owl",
            False,
            0,
            set(),
            {},
        )
        self.budget, self.spared, self.turns, self.views, self.small, self.life, self.flashed, self.gazing = (
            480,
            0.0,
            None,
            [],
            [],
            [],
            {},
            asyncio.Semaphore(1),
        )
        self.presses, self.rolled, self.deaths, self.deadly = [], 0.0, set(), []
        self.enough, self.summary, self.again, self.actions, self.shots, self.crashes, self.mishaps = (
            asyncio.Event(),
            None,
            None,
            0,
            0,
            0,
            [],
        )
        self.screens, self.history, self.reel_at, self.reels, self.jobs = {}, [], 0.0, 0, set()
        self.frames_seen, self.opened, self.use, self.dead, self.errors, self.odd_seen = 0, None, [], {}, set(), []
        self.shelf, self.acted, self.on = None, 0.0, ""
        self.use_shape = ""

    # ---------------------------------------------------------------- what the rest of the app calls

    def _can(self, what) -> bool:
        return False

    async def tell(self, text: str):
        self.talk.append({"who": "you", "text": text, "at": now()})
        self.orders.append(text)

    async def hold(self):
        self.clock.hold()

    async def go(self):
        self.clock.go()

    async def finish(self):
        self.enough.set()
        self.clock.go()

    async def give(self):
        raise DeviceGone("Bản build trên điện thoại chưa cho bạn chơi chen vào được")

    def say(self, text: str):
        self.on_step(f"{self.case.id} · {text}")

    async def run(self) -> Outcome:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.session = Seat(self.folder)
        kind, body = next(iter(self.case.steps[0].items()))
        try:
            if kind == "auto":  # what the file itself shows needs no phone
                for q in self.about["problems"]:
                    self._found(
                        findings.finding(
                            "error",
                            ["build", q["check"]],
                            q["title"],
                            q["severity"],
                            q["what"],
                            {"screen": "file build"},
                            {"path": [], "check": "build", "about": q["check"]},
                            expected={"cần": q["need"]},
                        )
                    )
            elif body["recipe"].get("check") == "build":
                return self._file_again(body["recipe"])
            await self._open()
            await (self._test(body) if kind == "auto" else self._recheck(body))
        except DeviceGone as e:
            self.out.reason, self.out.refused = str(e), True
        except Crashed:
            self.out.reason = "Game tự thoát" if not self.testing else ""
        finally:
            await asyncio.shield(asyncio.ensure_future(self._end()))
        return self.out

    async def _open(self, shape=""):
        self.phone = device.get(self.about, self.folder, shape)
        await self.phone.open(self.say)
        self.say(f"Cài {self.about['name']} vào {self.phone.name}")
        await self.phone.install(Path(self.build["command"][1]))
        source = (self.profile.data.get("source") or {}).get("path") or ""
        if self.shelf is None:
            texts = [(f"{self.about['name']}, texts inside the build", ". ".join(self.about["words"]))]
            self.shelf = await asyncio.to_thread(
                lambda: library.shelf(self.profile.id, lambda: [*texts, *library.documents(source)], self.build["id"])
            )
        self.session.hello = {
            "phone": self.phone.name,
            "capabilities": ["observe", "input", "reset", "capture"],
            "platform": self.about["platform"],
        }
        await self._start()

    async def _start(self):
        """Opens the game and waits until it draws; how long that takes is measured."""
        self.say(f"Mở game trên {self.phone.name}")
        self.whole, self.presses, began = [], [], time.monotonic()
        if self.life:
            self.life.append({"relaunch": 1})  # opened again, with all that was earned before
        await self.phone.start()
        first = None
        while time.monotonic() - began < 45:
            shot = await self._shot()
            if not sight.empty(shot):
                first = time.monotonic() - began
                break
            await self._alive()
            await asyncio.sleep(0.4)
        await asyncio.sleep(1.5)
        await self._settled(shot)
        await self.phone.look_how_held()
        if self.opened is None:
            self.opened = first
        if first is None:
            raise DeviceGone("Mở game 45 giây mà màn hình vẫn trống")

    async def _settled(self, last: Path, most=6.0):
        """The phone fades from its own opening picture into the game. What the AI learns the game from must show the game alone."""
        until = time.monotonic() + most
        while time.monotonic() < until:
            shot = await self._shot()
            if await asyncio.to_thread(film.changed, last, shot) < STILL:
                return
            last = shot
            await asyncio.sleep(0.3)

    async def _end(self):
        for job in list(self.jobs):
            if not self.enough.is_set() and not job.done():
                job.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        if self.phone:
            try:
                await self.phone.close()
            except Exception as e:  # our own tools; the results stand without them
                self.mishaps.append(f"{type(e).__name__}: {e}"[:200])
        for junk in (*self.folder.glob("reel-*.mp4"), self.folder / "hand.xctestrun"):
            junk.unlink(missing_ok=True)
        for junk in self.folder.glob("reel-*"):
            shutil.rmtree(junk, ignore_errors=True)
        self.out.findings = list(self.found.values())
        memory = [u["memory"] for u in self.use if u.get("memory")]
        self.out.data = {
            "summary": self.summary,
            "missions": self.told,
            "screens": self.swept,
            "actions": self.actions,
            "shots": self.shots,
            "again": self.again,
            "mishaps": self.mishaps,
            "hello": self.session.hello,
            "ai": {"model": self.mind.provider.name, "thoughts": len(self.thoughts)} if self._thinks() else None,
            "phone": {
                "name": self.phone.name if self.phone else "",
                "platform": self.about["platform"],
                "simulated": self.phone.simulated if self.phone else True,
                "opened": round(self.opened, 1) if self.opened else None,
                "memory": [memory[0], max(memory), memory[-1]] if memory else None,
                "frames": self.frames_seen,
            },
            "eyes": {"done": self.frames_seen},
            "errors_logged": len(self.errors),
            "launches": 1,
        }
        self.out.verdict = verdict.of_case([c["verdict"] for c in self.out.checks], blocked=bool(self.out.reason))
        self.session.journal.close()

    def _thinks(self) -> bool:
        return bool(self.mind and self.mind.provider and self.mind.provider.sharp)

    # ---------------------------------------------------------------- eyes

    async def _shot(self, name="") -> Path:
        self.shots += 1
        to = self.folder / f"{self.shots:03d}-{name or 'man'}.jpg"
        await self.phone.shot(to)
        shutil.copyfile(to, self.folder / "live.new")
        (self.folder / "live.new").replace(self.folder / "live.jpg")
        self.session.heard = time.monotonic()
        return to

    async def _alive(self):
        """Every step goes through here: a game that is gone is the worst there is to report."""
        if await self.phone.alive():
            return
        self.crashes += 1
        for _ in range(3):  # the system writes its report a moment later
            await asyncio.sleep(2)
            if said := await asyncio.to_thread(self.phone.crash, time.time() - 60):
                break
        last = next((s for s in reversed(self.whole) if "pause" not in s), None)
        pressed = next(
            (b.get("ui") or "" for s in reversed(self.whole[-2:]) for b in s.values() if isinstance(b, dict)), ""
        )  # one button, one crash, with or without a report
        if pressed and pressed not in self.deadly:
            self.deadly.append(pressed)
        if self.phone.simulated and GLITCH.search(said):
            self.mishaps.append("Máy ảo tự hỏng phần vẽ hình nên game tắt theo, không phải lỗi của game")
            raise Crashed
        own = [
            l for l in said.splitlines() if l.endswith(OWN)
        ]  # the lines of the game's own code say where it died; the system's are the same for every death
        top = (
            own[0].removesuffix(OWN)
            if own
            else next(
                (l for l in said.splitlines()[1:] if l.strip() and "libsystem" not in l),
                said.splitlines()[0] if said else "",
            )
        )
        if own and tuple(own) in self.deaths:  # died at the same place as before, whatever was pressed
            raise Crashed
        self.deaths.add(tuple(own))
        self._found(
            findings.finding(
                "error",
                ["crash", pressed.lower() or re.sub(r"0x[0-9a-f]+|\d+", "#", top)[:120] or str(last)[:80]],
                "Game tự thoát" + (f" khi {findings.step(last)}" if last else " khi vừa mở"),
                "P0",
                f"tiến trình game biến mất, lần thứ {self.crashes} trong lượt này"
                + (f": {top.strip()[:160]}" if top else ""),
                {"log": said[:1800], "screen": self._where(), "devices": [self.phone.name]},
                {"path": list(self.whole), "check": "crash"},
                expected={"cần": "Game chạy tiếp"},
                shot=self._last_shot(),
            )
        )
        raise Crashed

    def _where(self) -> str:
        return self.session.facts.get("màn", "")

    def _last_shot(self) -> str | None:
        shots = sorted(self.folder.glob("[0-9][0-9][0-9]-*.jpg"))
        return shots[-1].name if shots else None

    def _found(self, f: dict):
        id_ = findings.ident(self.profile.id, f)
        if id_ not in self.found:
            self.found[id_] = f
            self.session.note("found", title=f["title"], what=f["what"])

    def _listen(self):
        """The game's own cries for help in its log."""
        lines = self.phone.log().splitlines()
        for i, line in enumerate(lines):
            m = TROUBLE.match(line.strip())
            if not m:
                continue
            message = re.sub(r"/data/app/\S+?/(?=[^/\s]+(?:$|[\s\"\]]))", "", m[1].strip())[
                :240
            ]  # named anew with each install
            key = re.sub(r"\d+", "#", message)
            if key in self.errors:
                continue
            self.errors.add(key)
            self._found(
                findings.finding(
                    "error",
                    ["log", key],
                    f"Lỗi code: {message[:110]}",
                    "P1",
                    f"game báo lỗi này sau khi {findings.step(self.whole[-1]) if self.whole else 'mở lên'}",
                    {"log": "\n".join(lines[i : i + 10])[:1500], "screen": self._where(), "devices": [self.phone.name]},
                    {"path": list(self.whole), "check": "error", "message": message},
                    shot=self._last_shot(),
                )
            )

    # ---------------------------------------------------------------- the film

    async def _roll(self):
        """The camera runs all the time; each reel is looked through while the next one is filmed."""
        self.reels += 1
        self.reel_at = time.monotonic()
        await self.phone.film(self.folder / f"reel-{self.reels}.mp4")
        self.rolled = time.monotonic()

    async def _reel(self, whole=True) -> list[tuple[int, Path]]:
        """Ends the reel and gives its frames, a few a second and large enough to read. Every single frame of it is checked in the background."""
        number, path, at, where = self.reels, list(self.whole), time.monotonic() - self.reel_at, self._where()
        presses = [(t - self.rolled, n, ui) for t, n, ui in self.presses]
        video = await self.phone.cut()
        if not video:
            return []
        shots = await self.phone.frames(video, self.folder / f"reel-{number}", 640, max(0.12, at / 60))
        if whole:
            self._later(self._check_reel(number, video, path, where, presses))
        return shots

    def _later(self, job):
        task = asyncio.ensure_future(job)
        self.jobs.add(task)
        task.add_done_callback(self.jobs.discard)
        return task

    async def _check_reel(self, number, video, path, where, presses):
        folder = self.folder / f"reel-{number}-all"
        try:
            shots = await self.phone.frames(video, folder, 200, 0)
            cells = await asyncio.to_thread(lambda: [(at, film.small(f)) for at, f in shots])
            self.frames_seen += len(cells)
            for i in (await asyncio.to_thread(film.flashes, cells))[:2]:
                names = []
                for k, j in enumerate((i - 1, i, min(i + 3, len(shots) - 1))):
                    names.append(self.folder / f"flash-{number}-{i}-{'abc'[k]}.jpg")
                    shutil.copyfile(shots[j][1], names[-1])
                cuts, framed = (
                    self.folder / f"flash-{number}-{i}-cuts.png",
                    self.folder / f"flash-{number}-{i}-where.png",
                )
                how = sight.flashed(*names, cuts, framed) or "chớp"
                second = shots[i][0] / 1000
                late, steps, after = max(
                    (p for p in presses if p[0] <= second + 0.2), default=(-99, len(path), "")
                )  # the press it came from, not the last one of the reel
                way, after = path[:steps], after if second - late < 2.5 else ""
                on = next((s["on"] for s in reversed(way) if s.get("on")), where) if after else where
                self.session.note(
                    "flash", reel=number, second=round(second, 2), press=after, since=round(second - late, 2)
                )
                key = [
                    "flash",
                    how,
                    film.plain(cells[i][1]) or after.lower() or where,
                ]  # one blank picture that shows at several places is one fault
                if (known := self.flashed.get(tuple(key))) is not None:
                    if after and after not in known["title"] + known["what"]:
                        known["what"] += f"; cũng thấy khi bấm {after}"
                    continue
                self.flashed[tuple(key)] = f = findings.finding(
                    "look",
                    key,
                    f"Hình {how} trong chớp mắt " + (f"khi bấm {after}" if after else f"ở màn {where or 'này'}"),
                    "P2",
                    f"{how} ở giây {second:.2f} của đoạn phim rồi trở lại như cũ",
                    {
                        "screen": on,
                        "devices": [self.phone.name],
                        "strip": [
                            {"file": n.name, "frame": j, "ms": (k - 1) * 17}
                            for k, (n, j) in enumerate(zip(names, (i - 1, i, i + 1)))
                        ],
                    },
                    {"path": way, "check": "flash"},
                    sure=False,
                    expected={"cần": "Không có khung hình nào chớp lạ"},
                    shot=cuts.name if cuts.exists() else names[1].name,
                )
                self._found(f)
            if not self.phone.simulated:  # a simulated phone's speed says nothing about a real one
                for at, gap in film.stalls(cells, 250)[:3]:
                    self._found(
                        findings.finding(
                            "perf",
                            ["stall", where],
                            f"Khựng hình ở màn {where or 'này'}",
                            "P2" if gap > 700 else "P3",
                            f"đứng hình {gap} ms trong khi đang chuyển động",
                            {"screen": where, "devices": [self.phone.name], "ms": gap},
                            {"path": path, "check": "stall"},
                            sure=False,
                            expected={"cần": "Mỗi khung dưới 50 ms"},
                        )
                    )
        except (DeviceGone, OSError) as e:
            self.mishaps.append(f"Không xem được đoạn phim {number}: {e}"[:200])
        finally:
            film.clear(folder)

    # ---------------------------------------------------------------- the test

    async def _test(self, body):
        self.budget = body.get("seconds", 480)
        self.end = self.clock.now() + self.budget
        self.checks = set(body.get("checks") or ["ui", "perf", "look"])
        if not self._thinks():
            raise DeviceGone("Test bản build trên điện thoại cần AI biết nhìn ảnh. Mở trang AI và nối máy chủ.")
        shapes = bool(body.get("shapes")) and "ui" in self.checks
        close = self.end - max(45, body.get("seconds", 480) * (0.38 if shapes else 0.15))
        await self._roll()
        plan = await self._get_to_know(body.get("wish") or "")
        for n in range(6):
            for m in plan:
                if self.clock.now() > close or self.enough.is_set():
                    break
                await self._safely(self._mission(m, close))
            if self.enough.is_set() or close - self.clock.now() < 45 or not plan:
                break
            self.say("Còn giờ, AI nghĩ thêm việc để thử")  # what is left of the time is worth more than an early end
            try:
                plan = await ask.missions(
                    self.mind,
                    self.profile,
                    self.shelf,
                    self.about,
                    (self.mind.known(self.profile.id) or {}).get("features") or [],
                    body.get("wish") or "",
                    4,
                    [f"{t['goal']}: {t['verdict']}" for t in self.told],
                    list(self.screens),
                    [str(self.folder / f) for f in self._faces()],
                )
            except (TimeoutError, ValueError, RuntimeError) as e:
                self.mishaps.append(f"AI: {e}"[:200])
                break
        for drill in (self._leave_and_return, self._close_and_reopen):
            if not self.enough.is_set():
                await self._safely(self._awake())
                await self._safely(drill())
        await self._reel()
        if shapes and not self.enough.is_set():
            for shape in (
                ("small", "ipad") if self.about["platform"] == "ios" else ("small", "tablet")
            ):  # asked for, so all of them, late or not
                if not self.enough.is_set():
                    await self._safely(self._other_shape(shape), restart=False)
        self.say("Tổng kết")
        await asyncio.gather(*self.jobs, return_exceptions=True)
        await self._weigh_odds()
        self._tell_small()
        self._checks()
        self._listen()
        try:
            self.summary = await self.mind.sum_up(
                self.profile,
                body.get("wish") or "",
                self.told,
                [
                    f"[{f['severity']}] {f['title']}: {f['what']}" + ("" if f["sure"] else " (AI nghi ngờ)")
                    for f in self.found.values()
                ],
                self.thoughts,
            )
        except Exception as e:
            self.mishaps.append(f"Chưa viết được tổng kết: {e}"[:200])

    async def _safely(self, part, restart=True):
        """A crash ends one part, not the test: the game is opened again and the next part goes on."""
        try:
            await part
        except Crashed:
            if restart and self.crashes < 5:
                await self._start()
        except (TimeoutError, ValueError, RuntimeError) as e:  # the AI, not the game
            self.mishaps.append(f"AI: {e}"[:200])

    async def _awake(self):
        """What is lost on leaving can only be seen in a game that runs."""
        try:
            await self._alive()
        except Crashed:
            await self._start()

    async def _get_to_know(self, wish) -> list[dict]:
        """First from the file, then from the first screens. Known once, it is kept for the next build."""
        first = self.folder / self._last_shot()
        known = self.mind.known(self.profile.id)
        if not known:
            self.say("AI đang tìm hiểu đây là game gì")
            k = await ask.identify(self.mind, self.profile, self.about, [str(first)])
            known = {
                "about": k["about"],
                "loop": k["loop"] + " Controls: " + "; ".join(k["controls"]),
                "features": k["features"],
                "real_time": k["real_time"],
                "three_d": k["three_d"],
            }
            self.store.do(
                "insert into knowledge values(?,?,?) on conflict(project) do update set data=excluded.data, at=excluded.at",
                self.profile.id,
                json.dumps(known, ensure_ascii=False),
                now(),
            )
            if not self.store.pref(self.profile.id, "genre"):
                self.store.pref(self.profile.id, "genre", list(dict.fromkeys([k["kind"], k["also"]])))
            self._think(f"Đây là: {k['about']}", "", "")
        self.say("AI đang chọn việc để thử")
        plan = await ask.missions(
            self.mind, self.profile, self.shelf, self.about, known.get("features") or [], wish, 6, pictures=[str(first)]
        )
        return plan

    def _think(self, why, do, effect, odd=""):
        self.thoughts.append({"why": why, "do": do, "effect": effect, "ms": 0, "odd": odd, "n": len(self.thoughts) + 1})
        self.session.note("think", why=why, do=do, effect=effect, odd=odd)

    async def _breathe(self):
        while self.clock.held and not self.enough.is_set():
            await asyncio.sleep(0.4)

    async def _alert(self):
        """What the system itself puts over the game. Declined: the game has to live with a no."""
        box = await self.phone.alert()
        if not box:
            return
        if not box["buttons"]:
            await self._alive()
            return
        no = next(
            (b for b in box["buttons"] if re.search(r"(?i)don.?t|not|no\b|ask app|không|deny|cancel|later", b)),
            box["buttons"][0],
        )
        await self.phone.answer_alert(no)
        self.history.append(f"The phone asked: {box['title'][:80]}. Answered: {no}")
        await asyncio.sleep(1)

    async def _mission(self, m, close):
        self.say(f"Thử: {m['title']}")
        goal, start, begun, done, strip, last, waste = (
            m["goal"],
            len(self.history),
            self.clock.now(),
            False,
            None,
            "",
            0,
        )
        rounds, doubted, judged, puzzled, missing = 0, 0, None, 0, ""
        before = self.folder / self._last_shot()
        share = max(
            50, (close - begun) / (2.6 if not self.told else 3.6)
        )  # the first one is playing itself, and gets more
        shot = await self._shot()
        for n in range(TURNS):
            if self.enough.is_set() or self.clock.now() > min(close, begun + share * 1.3):
                break
            await self._breathe()
            await self._alive()
            pictures = [str(strip), str(shot)] if strip else [str(shot)]
            asked = time.monotonic()
            a = await ask.turn(
                self.mind,
                self.profile,
                self.shelf,
                goal,
                list(self.screens),
                self.history,
                pictures,
                bool(strip),
                self.about["platform"] == "android",
                self.orders[-3:],
                last,
                self._tempo() + (ask.ENOUGH if puzzled >= 3 else "") + self._again(start) + missing,
                self._deep(),
            )
            self._spare(time.monotonic() - asked)
            name = re.sub(r"^màn( hình)?\s+", "", a["screen"].replace("_", " ").strip().lower())[:40] or "?"
            self.session.facts = {"màn": name, "thấy": a["now"][:160]}
            self.session.state = {"screen": name}
            last = a["look_up"]
            self._meet(name, shot, world=bool(a.get("world")))
            if a.get("world"):
                self._behold(name, shot)
            if a["odd"].strip():
                self.odd_seen.append(
                    {
                        "text": a["odd"],
                        "look_up": last,
                        "log": [*self.history[-8:], f"NOW ({name}): {a['now']}"],
                        "pictures": pictures,
                        "shot": shot.name,
                        "path": list(self.whole),
                        "screen": name,
                    }
                )
            if a["done"] and n > 0:
                self.history.append(f"{name}: {a['now']} GOAL REACHED")
                judged = await self._weigh(m, start)
                if (
                    judged and judged["answer"] == "unclear" and doubted < 3
                ):  # said to be done, but nobody else sees that it happened
                    self.history[-1] = f"{name}: {a['now']} Not done yet, says the lead: {judged['because'][:200]}"
                    doubted += 1
                    missing = ask.MISSING.format(why=judged["because"][:200])
                    if a["act"] == "wait" or not a["what"].strip():
                        continue
                    a["stuck"] = (
                        False  # it named the press that is missing and took it for done: that press is made now
                    )
                else:
                    self._think(a["why"], "", a["now"])
                    done = True
                    break
            puzzled += bool(a["odd"].strip())
            if a["stuck"] and n > 2:
                self.history.append(f"{name}: {a['now']} GIVEN UP: {a['why']}")
                self._think(a["why"], "", "bỏ việc này, thử việc khác", a["odd"])
                if (key := next((k for k, n_ in reversed(self.dead.items()) if n_ == DEAD - 1), None)) and not a[
                    "odd"
                ].strip():  # given up over a control that kept still
                    self.odd_seen.append(
                        {
                            "text": f'The control "{key[1]}" on the screen {key[0]} did not react to the presses, and the task had to be given up',
                            "look_up": last,
                            "log": self.history[-8:],
                            "pictures": [str(shot)],
                            "shot": shot.name,
                            "path": list(self.whole),
                            "screen": key[0],
                        }
                    )
                break
            calm, again = shot, await self._shot()  # what moves by itself is no answer to a press
            waited = time.monotonic() - self.acted if self.acted else 0
            missing, strip = "", await self._act(a)
            self.acted = time.monotonic()
            shot = await self._shot()
            moved = await asyncio.to_thread(film.changed, again, shot)
            nothing = a["act"] in ("tap", "hold") and not await asyncio.to_thread(film.answered, calm, again, shot)
            effect = (
                "nothing visible changed"
                if nothing
                else "the whole screen changed"
                if moved > 0.6
                else "the screen changed"
            )
            if (
                a.get("world")
                and a["act"] in ("look", "swipe")
                and (r := await asyncio.to_thread(film.turned, again, shot))
                and 0.03 < abs(r) < 0.45
            ):
                effect = f"the view turned {'right' if r > 0 else 'left'} by {abs(r):.1f} of the picture"
            self.history.append(
                f"{len(self.history) + 1}. "
                + (f"[{waited:.0f}s passed] " if waited else "")
                + f"{name}: {a['now']} -> {a['act']} {a['what']}"
                + (f", {a['then_after']:.1f}s later tap {a['then']}" if a.get("then", "").strip() else "")
                + (f" every {a['every']:.2f}s for {a['seconds']:.0f}s" if a["act"] in ("beat", "pulse") else "")
                + f": {effect}"
            )
            self._think(
                a["why"],
                f"{a['act']} {a['what']}" + (f", rồi {a['then']}" if a.get("then", "").strip() else ""),
                effect,
                a["odd"],
            )
            self._silent(name, a, nothing, again, shot)
            self._listen()
            if time.monotonic() - self.reel_at > REEL:
                await self._reel()
                await self._roll()
            waste = waste + 1 if nothing else 0
            rounds += a["act"] in ("beat", "pulse")
            if waste >= 6 or rounds >= ROUNDS:
                break
        result = "tới đích" if done else "chưa tới đích"
        said = {"answer": "missed", "because": "Hết lượt trước khi tới đích"}
        after = self.folder / self._last_shot()
        try:
            j = judged if done and judged else await self._weigh(m, start)
            if done or j["answer"] == "broken":
                said = j
            if j["answer"] == "broken":
                self.odd_seen.append(
                    {
                        "text": f"{j['title']}: {j['observed']}",
                        "log": self.history[start:][-12:],
                        "pictures": [str(before), str(after)],
                        "shot": after.name,
                        "path": list(self.whole),
                        "screen": self._where(),
                        "mission": len(self.told),
                    }
                )
        except (TimeoutError, ValueError, RuntimeError) as e:
            self.mishaps.append(f"AI: {e}"[:200])
        self.told.append(
            {
                "title": m["title"],
                "goal": goal,
                "why": m["why"],
                "because": said.get("because", ""),
                "verdict": said["answer"] if done or said["answer"] == "broken" else "missed",
                "result": result,
                "moves": len(self.history) - start,
            }
        )
        if m.get("card"):
            playbook.record(
                self.store,
                self.profile.id,
                m["card"],
                self.mind.run,
                self.told[-1]["verdict"],
                self.told[-1]["because"],
            )

    def _spare(self, took: float):
        """A busy AI server must not eat up the test: what it takes beyond its usual pace does not count, up to the length of the test itself."""
        more = min(took - 5, self.budget - self.spared)
        if more > 0:
            self.spared += more
            self.clock.forgive(more)

    def _again(self, start) -> str:
        pressed = [
            m[1].strip().lower()
            for h in self.history[start:]
            if (m := re.search(r"-> (?:tap|hold) (.+?)(?:, [\d.]+s later tap .*)?: (?:nothing|the )", h))
        ]
        n = pressed[-6:].count(pressed[-1]) if pressed else 0
        return ask.AGAIN.format(what=pressed[-1][:40], n=n) if n >= 3 else ""

    async def _weigh(self, m, start) -> dict:
        return await self.mind.weigh(
            self.profile,
            m["goal"],
            m["right"],
            [*self._fair(), *self.history[start:]],
            {"screen": "see picture"},
            self.session.facts,
            str(self.folder / self._last_shot()),
        )

    def _deep(self) -> bool:
        return bool((self.mind.known(self.profile.id) or {}).get("three_d"))

    def _earlier(self, shot: Path) -> list[Path]:
        """The other screens met so far, for telling what only waits behind a box."""
        files = {self.folder / s["shot"] for s in self.swept if s.get("shot")} - {shot}
        return [f for f in files if f.exists()]

    def _faces(self) -> list[str]:
        """The screens met so far, a few of them, for whoever plans what to do next."""
        return list(
            dict.fromkeys(s["shot"] for s in self.swept if s.get("shot") and (self.folder / s["shot"]).exists())
        )[:3]

    def _runs_on(self) -> bool:
        return bool((self.mind.known(self.profile.id) or {}).get("real_time"))

    def _fair(self) -> list[str]:
        """Said to whoever judges a log of a game that does not wait."""
        grown = [
            "NOTE: [Ns passed] is the time before a move. Coins and the like that come in by themselves (trees, workers, shops, offline income) add up in that time, so a number may rise by more than the last press gives; that is no fault. Only a number that falls, or stays when it had to rise, or passes a limit tells something."
        ]
        return (
            [
                "NOTE: this game runs on while the tester thinks; [Ns passed] is how long nobody steered before a move. The player falling, being hit or losing in that time is the tester's slowness, never a fault, also when it shows only after the next press, and a press that comes after the round is over does nothing."
            ]
            if self._runs_on()
            else grown
        )

    def _tempo(self) -> str:
        """The rhythms tried so far and how far each one came: what a player learns by failing."""
        tried = [h for h in self.history if "-> beat" in h or "-> pulse" in h][-5:]
        said = [ask.REFLEX] if self._runs_on() else []
        if self.deadly:
            said.append(ask.DEADLY.format(what=", ".join(self.deadly[-4:])))
        if len(tried) > 1:
            said.append(
                "Rhythms tried in play so far, oldest first: "
                + " | ".join(re.sub(r"^\d+\. ", "", h)[-150:] for h in tried)
            )
        return " ".join(said)

    async def _act(self, a) -> Path | None:
        """One move of the finger. Long ones are filmed on a reel of their own, and come back as a strip of pictures."""
        self.actions, self.on = self.actions + 1, self._where()
        at, to, seconds, every, what = (
            [v / 1000 for v in a["at"]],
            [v / 1000 for v in a["to"]],
            a["seconds"],
            a["every"],
            a["what"].strip(),
        )
        at, to = [min(0.995, max(0.005, v)) for v in at], [min(0.995, max(0.005, v)) for v in to]
        long = a["act"] in ("beat", "pulse") or a["act"] in ("hold", "wait", "push") and seconds >= 1.5
        if long:
            await self._reel()
            await self._roll()
        if a["act"] == "look":
            return await self._look(*at)
        if a["act"] in ("tap", "hold", "beat", "pulse"):
            at = await self._exactly(what, at)
        step = {
            "tap": {"tap": {"ui": what, "at": at}},
            "hold": {"hold": {"ui": what, "at": at, "seconds": seconds or 1}},
            "swipe": {"drag": {"from": at, "to": to, "seconds": seconds or 0.35}},
            "push": {"push": {"from": at, "to": to, "seconds": min(8, max(1, seconds or 2))}},
            "beat": {"beat": {"at": at, "every": every, "seconds": seconds}},
            "pulse": {"beat": {"at": at, "every": every, "seconds": seconds, "held": True}},
            "wait": {"pause": seconds or 1},
            "back": {"back": {}},
        }[a["act"]]
        await self._do(step)
        if a.get("then", "").strip() and any(a["then_at"]):
            await self._do({"pause": round(min(5, max(0.2, a["then_after"])), 2)})
            await self._alive()  # else the second press would be blamed for what the first one did
            await self._do(
                {"tap": {"ui": a["then"].strip(), "at": [min(0.995, max(0.005, v / 1000)) for v in a["then_at"]]}}
            )
        strip = None
        if long:
            await asyncio.sleep(0.4)
            shots = await self._reel()
            strip = await asyncio.to_thread(film.strip, shots, self.folder / f"strip-{self.reels:03d}.jpg")
            await self._roll()
        await asyncio.sleep(0.7)
        await self._alert()
        return strip

    async def _exactly(self, what, at) -> list[float]:
        """On a wide screen the AI names the right button and points above it, the more it has to think of. Asked for that one thing alone it hits the middle."""
        if not what or not self.phone.wide:
            return at
        try:
            seen = await ask.find(self.mind, what, str(self.folder / self._last_shot()))
        except (TimeoutError, ValueError, RuntimeError):
            return at
        near = seen and abs(seen[0] - at[0]) < 0.12 and abs(seen[1] - at[1]) < 0.18
        return seen if near else at  # far off is another thing of the same name

    async def _look(self, x, y):
        """Turns the view so that a point comes to the middle. How far a finger's way turns it is found out with a small one first, and corrected each time it can be seen."""
        if self.turns is None:
            seen = [r / by for by in (0.05, -0.05) if (r := await self._sweep(by, 0)) is not None and abs(r) > 0.01]
            self.turns = sum(seen) / len(seen) if seen and min(seen) * max(seen) > 0 else 1.5
            self.session.note("turns", gain=round(self.turns, 2), seen=[round(s, 2) for s in seen])
        by = max(-0.4, min(0.4, (x - 0.5) / self.turns))
        up = max(-0.25, min(0.25, (y - 0.5) / self.turns)) if abs(y - 0.5) > 0.12 else 0
        r = await self._sweep(by, up)
        if r is not None and abs(by) > 0.02 and 0.3 < r / by / self.turns < 3:
            self.turns += (r / by - self.turns) * 0.4
        await self._alert()

    async def _sweep(self, by, up) -> float | None:
        before = self.folder / self._last_shot()
        await self._do(
            {
                "drag": {
                    "from": [round(0.7 - by / 2, 3), round(0.45 - up / 2, 3)],
                    "to": [round(0.7 + by / 2, 3), round(0.45 + up / 2, 3)],
                    "seconds": round(max(0.4, abs(by) * 3), 2),
                }
            }
        )
        await asyncio.sleep(0.5)
        r = await asyncio.to_thread(film.turned, before, await self._shot())
        return r if r is None or abs(r) < 0.45 else None

    async def _do(self, step: dict):
        """A step in the words the report and the replay use. Kept, so that the way can be walked again."""
        kind, b = next(iter(step.items()))
        if self.on:
            step, self.on = {**step, "on": self.on}, ""  # where this move began, so that detours can be left out later
        self.whole.append(step)
        self.life.append(step)
        if kind != "pause":
            self.presses.append((time.monotonic(), len(self.whole), b.get("ui", "") if isinstance(b, dict) else ""))
        self.session.note("act", **step)
        p = self.phone
        if kind == "tap":
            await p.tap(*b["at"])
        elif kind == "hold":
            await p.tap(*b["at"], hold=min(12, max(0.4, b["seconds"])))
        elif kind == "drag":
            await p.swipe(b["from"], b["to"], min(5, max(0.12, b["seconds"])))
        elif kind == "push":
            await p.push(b["from"], b["to"], b["seconds"])
        elif kind == "beat":
            every, seconds, began = (
                min(3, max(0.12, b["every"] or 0.5)),
                min(12, max(2, b["seconds"] or 5)),
                time.monotonic(),
            )
            await p.beat(*b["at"], every, seconds, hold=every / 2 if b.get("held") else 0.06)
            await asyncio.sleep(
                max(0, seconds - (time.monotonic() - began))
            )  # the last press is not the end of the picture
        elif kind == "back":
            await p.back()
        else:
            await asyncio.sleep(min(12, b))

    def _silent(self, name, a, nothing, before, after):
        """A button that does not answer three honest presses."""
        key = (name, a["what"].strip().lower())
        self.dead[key] = self.dead.get(key, 0) + 1 if nothing and a["act"] == "tap" else 0
        if self.dead[key] == DEAD:
            self.odd_seen.append(
                {
                    "text": f'The control "{a["what"]}" on the screen {name} did not react to {DEAD} presses in its middle',
                    "log": self.history[-8:],
                    "pictures": [str(before), str(after)],
                    "shot": after.name,
                    "path": list(self.whole),
                    "screen": name,
                }
            )

    # ---------------------------------------------------------------- every screen, looked at once

    def _meet(self, name, shot, phone="", world=False):
        key = (phone or self.phone.name, name)
        looks = self.looks.setdefault(key, [])
        if len(looks) >= 3 or len(self.places_swept) > 24 or any(film.changed(old, shot) < 0.5 for old in looks):
            return  # the AI may call a box by the name of the screen under it, so what looks quite different is looked at too
        looks.append(shot)
        self.places_swept.add((*key, len(looks)))
        self.screens.setdefault(name, shot.name)
        entry = {
            "screen": name,
            "device": key[0],
            "shot": shot.name,
            "size": list(self.phone.pixels),
            "faults": [],
            "measured": True,
        }
        self.swept.append(entry)
        for f in sight.faults(shot):
            self._found(
                findings.finding(
                    "look",
                    [f["check"], name],
                    f["title"],
                    f["severity"],
                    f"{f['what']}, ở màn {name}",
                    {"screen": name, "rect": f["rect"], "devices": [key[0]]},
                    {"path": list(self.whole), "check": f["check"]},
                    sure=False,
                    shot=shot.name,
                )
            )
        if "ui" in self.checks or "look" in self.checks:
            self._later(
                self._inspect(
                    name,
                    shot,
                    key[0],
                    entry,
                    list(self.whole),
                    self.phone.points if hasattr(self.phone, "points") else None,
                    self.phone.wide,
                    world,
                )
            )

    async def _inspect(self, name, shot, phone, entry, path, points, wide, world=False):
        """Looks for what is broken on one screen, and measures its buttons, while the game goes on."""
        try:
            look = lambda: asyncio.gather(
                ask.faults(self.mind, self.profile, self.shelf, name, str(shot), phone, world),
                ask.controls(self.mind, str(shot)),
            )
            try:
                doubts, buttons = await look()
            except (TimeoutError, ValueError, RuntimeError):  # a busy server; the screen is worth a second try
                await asyncio.sleep(5)
                doubts, buttons = await look()
            for q in doubts:
                if (
                    world
                    and q["kind"] in ("place", "covered", "missing")
                    and not re.search(r"(?i)chữ|nút|text|button|icon|label|biểu tượng", q["thing"])
                ):
                    continue
                if q["kind"] == "unreadable" and re.search(
                    r"(?i)contrast|tương phản|màu|colou?r|blend|chìm|mờ|faint|dark|light", q["what"]
                ):
                    if (ratio := await asyncio.to_thread(sight.contrast, shot, q["box"])) >= CONTRAST:
                        continue  # a matter of numbers, and the numbers are fine
                    q["measured"] = round(ratio, 1)
                if q["kind"] in ("unreadable", "covered") and await asyncio.to_thread(
                    sight.dimmed, shot, q["box"], self._earlier(shot)
                ):
                    continue
                said = await ask.sure(self.mind, self.profile, sight.close_up(shot, q["box"]), q, name)
                if said and (
                    later := await self._moved_on(shot, q["box"])
                ):  # something flies or shines there: it has to be wrong a moment later too
                    said = await ask.sure(self.mind, self.profile, sight.close_up(later, q["box"]), q, name)
                if not said:
                    continue
                x1, y1, x2, y2 = q["box"]
                rect = [x1, y1, x2 - x1, y2 - y1]
                entry["faults"].append({"rect": rect})
                listed = [f"{f['title']}: {f['what']}" for f in self.found.values() if f["spot"].get("claim")]
                if await ask.same_problem(self.mind, f"{said['title']}: {said['seen']} ({name})", listed):
                    continue
                self._found(
                    findings.finding(
                        "ui",
                        ["seen", name, q["kind"], q["thing"].lower()[:30]],
                        said["title"],
                        said["severity"],
                        f"{ask.TOLD[q['kind']]}, ở màn {name} trên {phone}",
                        {"screen": name, "rect": rect, "devices": [phone], "claim": f"{q['thing']}: {q['what']}"},
                        {
                            "path": path,
                            "check": "seen",
                            "question": f"{q['thing']}: {q['what']}",
                            "label": name,
                            "device_shape": self.use_shape,
                        },
                        sure=False,
                        expected={"cần": said["usual"]},
                        shot=shot.name,
                    )
                )
            if points:
                w, h = (points[1], points[0]) if wide else points
                tiny = [
                    c
                    for c in buttons
                    if min((c["box"][2] - c["box"][0]) * w, (c["box"][3] - c["box"][1]) * h) < FINGER * 0.72
                ]
                if tiny:  # measured again: a frame drawn a little tight must not make a button small
                    second = await ask.controls(self.mind, str(shot))
                    small = []
                    for c in tiny:
                        twin = next((o for o in second if sight.same(c["box"], o["box"])), None)
                        size = (
                            max(
                                min((o["box"][2] - o["box"][0]) * w, (o["box"][3] - o["box"][1]) * h) for o in (c, twin)
                            )
                            if twin
                            else FINGER
                        )
                        if size < FINGER * 0.72:
                            b = c["box"]
                            small.append((size, c["name"], [b[0], b[1], b[2] - b[0], b[3] - b[1]]))
                            entry["faults"].append({"rect": small[-1][2]})
                    if small:
                        self.small.append(
                            {
                                "screen": name,
                                "phone": phone,
                                "buttons": sorted(small, key=lambda s: s[0]),
                                "path": path,
                                "shape": self.use_shape,
                                "shot": shot.name,
                            }
                        )
        except asyncio.CancelledError:
            raise
        except Exception as e:  # one screen not looked at; said in the report
            self.mishaps.append(f"AI chưa soi được màn {name}: {e or 'máy chủ AI không trả lời kịp'}"[:200])

    def _tell_small(self):
        """One cause, the scale of the whole menu, so one line in the list, with the worst screen as its picture."""
        if not self.small:
            return
        self.small.sort(key=lambda s: s["buttons"][0][0])
        worst, screens = self.small[0], {s["screen"] for s in self.small}
        count = len({(s["screen"], n.lower()) for s in self.small for _, n, _ in s["buttons"]})
        told = "; ".join(
            f"màn {s['screen']} ({s['phone']}): " + ", ".join(f"{n} {z:.0f}" for z, n, _ in s["buttons"][:4])
            for s in self.small[:8]
        )
        names = ", ".join(n for _, n, _ in worst["buttons"][:5])
        self._found(
            findings.finding(
                "ui",
                ["small"],
                f"{count} nút quá nhỏ so với ngón tay, ở {len(screens)} màn"
                if count > 1
                else f"Nút quá nhỏ so với ngón tay: {names}",
                "P3",
                f"Cạnh ngắn, tính bằng điểm, nên từ {FINGER} trở lên. {told}",
                {
                    "screen": worst["screen"],
                    "rect": worst["buttons"][0][2],
                    "devices": sorted({s["phone"] for s in self.small}),
                    "claim": "",
                },
                {
                    "path": worst["path"],
                    "check": "seen",
                    "question": f"These buttons are too small for a finger: {names}",
                    "label": worst["screen"],
                    "device_shape": worst["shape"],
                },
                sure=False,
                expected={"cần": f"Cạnh ngắn từ {FINGER} điểm"},
                shot=worst["shot"],
            )
        )

    def _behold(self, name, shot):
        """A new view of a 3D world is held against real life, a limited number of times."""
        if (
            "look" not in self.checks
            or len(self.views) >= VIEWS
            or any(film.changed(old, shot) < 0.4 for old in self.views[-6:])
        ):
            return
        self.views.append(shot)
        self._later(self._beheld(name, shot, list(self.whole)))

    async def _beheld(self, name, shot, path):
        try:
            async with self.gazing:
                for q in await self.mind.unreal(self.profile, await asyncio.to_thread(sight.parts, shot), []):
                    said = await self.mind.doubted(
                        self.profile, await asyncio.to_thread(sight.close_up, shot, q["box"]), []
                    )
                    if not said:
                        continue
                    x1, y1, x2, y2 = q["box"]
                    title = f"{said['thing']}: {WRONG[said['fault']]}"
                    if await ask.same_problem(
                        self.mind, title, [f["title"] for f in self.found.values() if f["key"][0] == "unreal"]
                    ):
                        continue
                    self._found(
                        findings.finding(
                            "look",
                            ["unreal", name, said["fault"], re.sub(r"\W+", " ", said["thing"].lower())[:50]],
                            title,
                            "P2",
                            f"{said['place']}. {q['what']}",
                            {
                                "screen": name,
                                "rect": [round(v, 3) for v in (x1, y1, x2 - x1, y2 - y1)],
                                "votes": said["votes"],
                                "devices": [self.phone.name],
                                "claim": q["what"],
                            },
                            {"path": path, "check": "seen", "question": f"{title} ({said['place']})", "label": name},
                            sure=False,
                            expected={"cần": said["usual"]},
                            shot=shot.name,
                        )
                    )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.mishaps.append(f"AI chưa soi được cảnh 3D ở màn {name}: {e or 'máy chủ AI không trả lời kịp'}"[:200])

    async def _moved_on(self, shot, box) -> Path | None:
        """The next picture of the same screen, when this spot looks different on it."""
        later = self.folder / f"{int(shot.name[:3]) + 1:03d}-man.jpg"
        for _ in range(20):
            if later.exists():
                break
            await asyncio.sleep(0.5)
        else:
            return None
        await asyncio.sleep(0.2)
        try:
            return (
                later
                if await asyncio.to_thread(film.changed, shot, later) < 0.5
                and await asyncio.to_thread(film.changed, shot, later, box) > 0.05
                else None
            )
        except OSError:
            return None

    async def _weigh_odds(self):
        """What struck the player, judged with a cool head. Told twice, it counts once."""
        listed = [
            f"{f['title']}: {f['what']}" for f in self.found.values() if f["recipe"].get("check") == "crash"
        ]  # that the game was gone is told already
        for o in self.odd_seen[:14]:
            try:
                if await ask.same_problem(self.mind, o["text"], listed):
                    continue
                listed.append(o["text"])
                there = [str(p) for p in o["pictures"] if Path(p).exists()]
                if (
                    o["path"]
                    and "tap" in o["path"][-1]
                    and await ask.behind(self.mind, there, o["path"][-1]["tap"]["at"])
                ):  # before and after it: so it was no answer to the press
                    self.session.note("judged", text=o["text"], real=False, rule="hộp đang mở chặn nút phía sau")
                    self._took_back(o, "Có hộp đang mở nên nút phía sau bị chặn")
                    continue
                j = await ask.honest(
                    self.mind,
                    self.profile,
                    self.shelf,
                    o["text"],
                    [*o["log"][-12:], *self._fair()],
                    there,
                    o.get("look_up", ""),
                )
            except (TimeoutError, ValueError, RuntimeError) as e:
                self.mishaps.append(f"AI: {e}"[:200])
                continue
            self.session.note("judged", text=o["text"], real=j["real"], rule=j["rule"])
            if not j["real"]:
                self._took_back(o, j["rule"])
            if j["real"]:
                self._found(
                    findings.finding(
                        j["kind"],
                        ["odd", o["screen"], j["title"].lower()],
                        j["title"],
                        j["severity"],
                        j["observed"],
                        {"screen": o["screen"], "devices": [self.phone.name]},
                        {"path": o["path"], "check": "claim", "question": o["text"], "label": o["screen"]},
                        sure=False,
                        expected={"cần": j.get("usual", "")},
                        shot=o["shot"],
                    )
                )

    def _took_back(self, o, why):
        """The report must not call a task broken when the closer look did not agree."""
        if "mission" in o and o["mission"] < len(self.told) and self.told[o["mission"]]["verdict"] == "broken":
            self.told[o["mission"]].update(verdict="unclear", because=f"Xét lại thì chưa đủ để gọi là lỗi: {why}"[:300])

    def _checks(self):
        all_ = list(self.found.values())
        for kinds, rule in (
            (("error",), "SYS-A06"),
            (("ui",), "SYS-A01"),
            (("logic", "look"), "SYS-A04"),
            (("perf",), "SYS-A02"),
        ):
            if rule == "SYS-A02" and self.about["platform"] == "ios":
                continue
            mine = [f for f in all_ if f["kind"] in kinds]
            self._check(
                rule,
                verdict.FAIL
                if any(f["sure"] and f["severity"] in ("P0", "P1") for f in mine)
                else verdict.REVIEW
                if mine
                else verdict.PASS
                if self.actions
                else verdict.BLOCKED,
                {},
                {"vấn đề": len(mine)},
            )

    def _check(self, rule, how, expected, observed, shot=None):
        self.out.checks.append(
            {
                "step": 1,
                "rule": rule,
                "rule_rev": 1,
                "verdict": how,
                "expected": expected,
                "observed": observed,
                "shot": shot,
                "scene": self._where(),
            }
        )

    # ---------------------------------------------------------------- what every phone does to every game

    async def _leave_and_return(self):
        self.say("Bấm Home giữa chừng rồi quay lại")
        before, life = await self._shot("truoc"), [*self.life[:LIFE], {"home": 8}]
        self.whole.append({"home": 8})
        self.life.append({"home": 8})
        await self._reel()  # what the phone itself draws on the way out and back is not the game's picture
        await self.phone.home()
        await asyncio.sleep(8)
        await self._alive()
        await self.phone.back_to_game()
        await asyncio.sleep(3)
        await self._alive()
        await self._drilled(
            "leave",
            "Bấm Home rồi quay lại",
            "the player pressed Home, waited 8 seconds and opened the game again",
            before,
            await self._shot("sau"),
            life,
        )

    async def _close_and_reopen(self):
        self.say("Tắt hẳn rồi mở lại")
        if self.use is not None:
            self.use.append(await self.phone.use())
        before, way, life = await self._shot("truoc"), list(self.whole), [*self.life[:LIFE], {"relaunch": 1}]
        await self._reel()
        await self.phone.stop()
        await asyncio.sleep(1)
        await self._start()
        self.whole = [*way, {"relaunch": 1}]
        await self._drilled(
            "reopen",
            "Tắt hẳn rồi mở lại",
            "the game was closed for good and opened again; it is now at its first screens",
            before,
            await self._shot("sau"),
            life,
        )

    async def _drilled(self, key, title, what, before, after, life):
        j = await ask.kept(self.mind, self.profile, self.shelf, what, str(before), str(after))
        if (
            j["answer"] == "broken"
        ):  # a second look before anyone is troubled, on a new picture: it may still have been loading
            await asyncio.sleep(8)
            await self._alive()
            after = await self._shot("sau")
            j = await ask.kept(self.mind, self.profile, self.shelf, what, str(before), str(after))
        self.told.append(
            {
                "title": title,
                "goal": what,
                "why": "Điện thoại luôn bị ngắt giữa chừng",
                "because": j["observed"],
                "verdict": j["answer"],
                "result": "tới đích",
                "moves": 1,
            }
        )
        self.history.append(f"{what}: {j['after']}")
        if j["answer"] == "broken":
            self._found(
                findings.finding(
                    "logic",
                    [key],
                    j.get("title", "").strip() or f"{title} thì bị mất hoặc hỏng",
                    "P1",
                    j["observed"],
                    {"screen": self._where(), "devices": [self.phone.name]},
                    {"path": life, "check": "kept", "question": j["observed"], "label": self._where()},
                    sure=False,
                    expected={"cần": "Những gì của người chơi (xu, cấp, vật phẩm) vẫn còn nguyên"},
                    shot=after.name,
                )
            )

    async def _other_shape(self, shape):
        """The same first way on a screen of another shape: where do things end up?"""
        walked = [s for s in self.first_way() if "tap" in s][:5]
        self.say(f"Thử trên {SHAPES[shape]}")
        first = self.phone
        self.use_shape = shape
        if self.about["platform"] == "ios":
            await first.close(rest=False)
            await self._open(shape)
        else:
            await self.phone.shape(shape)
            await self._start()
            try:
                await self._alive()
            except Crashed:  # often only the emulator's own drawing: once more, and what falls twice is left out
                await self._start()
                await self._alive()
        label = self.phone.name if self.about["platform"] == "ios" else SHAPES[shape]
        shot, names = await self._shot(shape), list(self.screens)
        self._meet(names[0] if names else "đầu tiên", shot, label)
        for step in walked:
            at = await ask.find(self.mind, step["tap"]["ui"] or "the main button", str(shot))
            if at is None:
                await asyncio.sleep(2)
                shot = await self._shot(shape)
                at = await ask.find(self.mind, step["tap"]["ui"] or "the main button", str(shot))
            if at is None:
                break
            await self._do({"tap": {"ui": step["tap"]["ui"], "at": at}})
            await asyncio.sleep(2)
            await self._alive()
            shot = await self._shot(shape)
            self._meet(step.get("to") or f"sau khi bấm {step['tap']['ui']}", shot, label)
        await asyncio.gather(*self.jobs, return_exceptions=True)
        if self.about["platform"] == "android":
            await self.phone.shape(None)

    def first_way(self) -> list[dict]:
        """From the first screen into play, as it was walked at the beginning; with each press the screen it led to."""
        try:
            lines = [json.loads(l) for l in (self.folder / "events.jsonl").read_text("utf-8").splitlines()]
        except (OSError, ValueError):
            return []
        return [{k: l[k] for k in l if k in ("tap", "drag", "push")} for l in lines if l["kind"] == "act"][:12]

    # ---------------------------------------------------------------- one problem, once more

    def _file_again(self, r) -> Outcome:
        hit = next((q for q in self.about["problems"] if q["check"] == r["about"]), None)
        self.again = {"still": bool(hit), "seen": hit["what"] if hit else "không còn", "trail": [], "own": True}
        self._check(
            "SYS-A05", verdict.FAIL if hit else verdict.PASS, {"cần": "Không còn lỗi"}, {"thấy": self.again["seen"]}
        )
        return self.out

    async def _recheck(self, body):
        """The same way from a freshly installed game, the direct one first. Buttons are looked for by what is on them, so a moved button is still found."""
        self.testing = False
        r = body["recipe"]
        full = [s for s in r.get("path") or [] if "start" not in s]
        short = (
            [*full[:9], full[-1]]
            if r.get("check") == "kept" and len(full) > 14
            else direct(full)
            if r.get("check") != "kept"
            else full
        )  # something has to be earned before it can be lost
        still, seen, shot, clip, used = None, "", None, None, full
        for n, way in enumerate([short, full] if len(short) < len(full) else [full]):
            if n:
                self.say("Đường tắt không thấy, đi lại đủ đường")
                await self.phone.install(Path(self.build["command"][1]))
                await self._start()
                self.whole, self.presses, self.errors = [], [], set()
            still, seen, shot, clip = await self._once_more(r, way, body.get("clip"))
            if still:
                used = way
                break
        self.again = {
            "still": still,
            "seen": seen,
            "trail": [],
            "own": True,
            "clip": clip,
            "strip": None,
            "log": "",
            "place": None,
            "used": used,
        }
        if still is None:
            self.out.reason = seen or "AI không chắc có còn hay không"
            return
        self._check(
            "SYS-A05",
            verdict.FAIL if still else verdict.PASS,
            {"cần": "Không còn lỗi"},
            {"thấy": seen},
            shot.name if shot else None,
        )

    async def _once_more(self, r, way, film_it):
        check, still, seen, shot, clip, shots, flashed, earlier = r.get("check"), None, "", None, None, [], 0, None
        if check == "claim" and way and ("home" in way[-1] or "relaunch" in way[-1]):
            check = "kept"

        async def reel():
            nonlocal flashed
            shots.extend(await self._reel(whole=False))
            if check == "flash":
                into = self.folder / "reel-all"
                flashed += len(
                    film.flashes(
                        [
                            (at, film.small(f))
                            for at, f in await self.phone.frames(self.folder / f"reel-{self.reels}.mp4", into, 200, 0)
                        ]
                    )
                )
                film.clear(into)

        try:
            await self._roll()
            for n, step in enumerate(way):
                self.say(f"Đi lại đường cũ, bước {n + 1}/{len(way)}")
                if n == len(way) - 1 and check in ("claim", "kept") and self._thinks():
                    earlier = await self._shot("truoc")
                await self._walk(step)
                self._listen()
                if time.monotonic() - self.reel_at > REEL and n < len(way) - 1:
                    await reel()
                    await self._roll()
            await asyncio.sleep(1.5)
            await self._alive()
            shot = await self._shot("recheck")
            await reel()
            if check == "crash":
                still, seen = False, "không còn tự thoát"
            elif check == "error":
                still = re.sub(r"\d+", "#", r["message"]) in self.errors
                seen = r["message"] if still else "không còn trong log"
            elif check == "flash":
                still, seen = bool(flashed), f"chớp {flashed} lần" if flashed else "không còn chớp"
            elif check == "kept":
                await asyncio.sleep(2)
                shot = await self._shot("recheck")
                said = await ask.kept(
                    self.mind,
                    self.profile,
                    self.shelf,
                    "the game was closed for good and opened again"
                    if "relaunch" in way[-1]
                    else "the player pressed Home, waited and opened the game again",
                    str(earlier),
                    str(shot),
                )
                still, seen = {"broken": True, "held": False}.get(said["answer"]), said["observed"]
            else:
                said = await self.mind.still_there(
                    self.profile,
                    r.get("question") or self.case.title,
                    {"what was just done": [findings.step(s) for s in way[-6:]]},
                    str(shot),
                    str(earlier) if earlier else None,
                )
                still, seen = {"yes": True, "no": False}.get(said["answer"]), said["because"]
        except Crashed:
            still, seen = (True, "game lại tự thoát") if check == "crash" else (None, "game tự thoát trên đường đi")
            await reel()
        if film_it and still and shots and await asyncio.to_thread(film.moving, shots, self.folder / "clip.gif"):
            clip = "clip.gif"
        return still, seen, shot, clip

    async def _walk(self, step):
        kind, b = next(iter(step.items()))
        await self._alive()
        if kind == "home":
            await self.phone.home()
            await asyncio.sleep(b)
            return await self.phone.back_to_game()
        if kind == "relaunch":
            await self.phone.stop()
            return await self._start()
        if kind in ("tap", "hold") and b.get("ui") and self._thinks():
            for _ in range(3):
                at = await ask.find(self.mind, b["ui"], str(await self._shot()))
                if at:
                    step = {kind: {**b, "at": at}}
                    break
                await asyncio.sleep(1.5)
        await self._do(step)
        await asyncio.sleep(1.2)
        await self._alert()
