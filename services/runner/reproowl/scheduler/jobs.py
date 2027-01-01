"""
The queue. An open Editor plays one game at a time; built Players run side by side with it and with each other. Each job owns its Player,
its clock and its budget, and always leaves a readable report. Explaining what was found goes on in the background.
"""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

from reproowl import paths
from reproowl.brain import ai
from reproowl.brain.mind import BROKEN, Mind
from reproowl.core import facts, findings, report, room, verdict
from reproowl.core import profile as profiles
from reproowl.core.clock import Clock
from reproowl.core.profile import BadProfile
from reproowl.core.store import LIVE, Store, now, run_name
from reproowl.play import compare, repeat, touch
from reproowl.play.engine import SYSTEM_RULES, Play
from reproowl.scheduler import auto
from reproowl.targets import device, editors, emulator

WATCH = 10  # seconds between looks at the machine while games run
AI_STEPS = {"play", "look", "auto", "recheck"}
OPTIONS = ("test", "recheck", "models", "watch")


class Cancelled(Exception):
    pass


def checksum(command: list[str]) -> str:
    """Of the code in the build, so a build swapped under the same name is noticed."""
    exe, digest = Path(command[0]), hashlib.sha256()
    app = next((p for p in exe.parents if p.suffix == ".app"), None)
    files = (
        sorted((app / "Contents/Resources/Data/Managed").glob("*.dll"))
        + [app / "Contents/Resources/Data/globalgamemanagers"]
        if app
        else [Path(p) for p in command if Path(p).is_file()]
    )
    for f in files:
        digest.update(f.name.encode() + hashlib.sha256(f.read_bytes()).digest())
    return digest.hexdigest()


class Job:
    """One run on its way."""

    def __init__(self, number: int, lane: str):
        self.number, self.lane = number, lane
        self.clock = Clock()
        self.play: Play | None = None
        self.case_task: asyncio.Task | None = None
        self.task: asyncio.Task | None = None
        self.lead = ""  # said before what the case itself says it is doing


class Runner:
    def __init__(self, store: Store, url: str):
        self.store, self.url = store, url
        self.wake, self.task, self.thinker, self.guard = asyncio.Event(), None, None, None
        self.jobs: dict[int, Job] = {}
        self.cancel: dict[int, str] = {}
        self.ending = False
        self.thinking: str = ""  # what the AI is doing in the background, for the screen
        self.puzzle = asyncio.Event()
        self.auto = auto.Auto(
            store,
            self._by_itself,
            lambda project: bool(
                store.one(
                    "select id from runs where project=? and status in ('QUEUED','STARTING','RUNNING','RECOVERING')",
                    project,
                )
            ),
        )
        self.keeper = None

    @property
    def current(self) -> int | None:
        return min(self.jobs, default=None)

    @property
    def play(self) -> Play | None:
        return next((j.play for _, j in sorted(self.jobs.items()) if j.play), None)

    @property
    def side_by_side(self) -> int:
        """How many built Players may run at once. Each takes a game's worth of memory."""
        file = paths.home() / "settings.json"
        return max(1, min(8, int((json.loads(file.read_text("utf-8")) if file.exists() else {}).get("players", 2))))

    def begin(self):
        for number in self.store.adopt():
            self._cut_off(number, "Dịch vụ khởi động lại giữa phiên")
        self.task = asyncio.create_task(self._loop())
        self.thinker = asyncio.create_task(self._ponder())
        self.guard = asyncio.create_task(self._watch())
        self.keeper = asyncio.create_task(self.auto.watch())
        self.wake.set()

    async def end(self):
        self.ending = True
        # One cancel can be spent on a job that was being stopped at that very moment, so ask until it is really over.
        while left := {
            t
            for t in (self.task, self.thinker, self.guard, self.keeper, *(j.task for j in self.jobs.values()))
            if t and not t.done()
        }:
            for t in left:
                t.cancel()
            await asyncio.wait(left, timeout=15)
        await device.Simulator.cool()
        await emulator.cool()

    # ---------------------------------------------------------------- asking for work

    def start(
        self,
        project: str,
        build_id: str,
        mode="regression",
        suite=None,
        limits=None,
        request_id=None,
        ai_mode=None,
        parent_issue=None,
        changed=None,
        goal: dict | None = None,
        options: dict | None = None,
    ) -> dict:
        if request_id:
            old = self.store.one("select id, status from runs where request_id=?", request_id)
            if old:
                return {"run_id": run_name(old["id"]), "status": old["status"], "existing": True}
        p, build, plan = self.plan(project, build_id, mode, suite, changed)
        want = dict(limits or {})
        if "retries" in want:  # the short name in the spec means reproduction attempts
            want.setdefault("reproduce_attempts", want.pop("retries"))
        ceiling = {"wall_minutes": 480, "workers": 1, "reproduce_attempts": 20, "recoveries": 3, "case_minutes": 60}
        cap = dict(p.limits)
        for k, v in want.items():
            if k not in ceiling or not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                raise BadProfile(f"giới hạn không hợp lệ: {k}={v}")
            cap[k] = min(v, ceiling[k])
        mode_ai = ai_mode or (p.data.get("ai") or {}).get("mode") or "off"
        try:
            provider = ai.provider(
                {**(p.data.get("ai") or {}), "mode": mode_ai}
            )  # a bad setting is refused now, not at 3 am
        except ValueError as e:
            raise BadProfile(str(e))
        if mode == "goal":
            goal = {
                "goal": str((goal or {}).get("goal") or "").strip()[:400],
                "until": list((goal or {}).get("until") or [])[:5],
            }
            if not goal["goal"]:
                raise BadProfile("Hãy nói mục tiêu cho AI")
            for line in goal["until"]:
                facts.parse(line)
        if mode in ("goal", "learn") and provider is None:
            raise BadProfile("Việc này cần AI. Mở trang AI và nhập địa chỉ máy chủ của bạn.")
        if mode in OPTIONS:
            goal = dict(options or {})
        if build["command"].startswith('["' + editors.COMMAND) and project not in editors.Editor.open:
            raise BadProfile("Unity Editor của game này chưa mở, hoặc chưa cài plugin ReproOwl")
        number = self.store.insert(
            "runs",
            request_id=request_id,
            project=project,
            build=build_id,
            mode=mode,
            status="QUEUED",
            plan=[list(x) for x in plan],
            limits=cap,
            ai_mode=mode_ai,
            profile_rev=p.rev,
            parent_issue=parent_issue,
            created=now(),
            goal=goal if mode == "goal" or mode in OPTIONS else "",
        )
        self.wake.set()
        return {"run_id": run_name(number), "status": "QUEUED"}

    def plan(self, project: str, build_id: str, mode="regression", suite=None, changed=None):
        """(profile, build, cases with reasons): what a run would do, without queueing it."""
        p = profiles.load(project)
        build = self.store.one("select * from builds where id=? and project=?", build_id, project)
        if build is None:
            raise BadProfile(f"build {build_id} chưa đăng ký cho {project}")
        if mode not in ("regression", "full", "recent", "chaos", "learn", "goal", "test", "recheck", "models", "watch"):
            raise BadProfile(f"chế độ không có: {mode}")
        if mode == "recent" and changed is None and not suite:
            source = (p.data.get("source") or {}).get("path")
            if not source or not Path(source).is_dir():
                raise BadProfile("hồ sơ chưa có source.path để đọc thay đổi")
            changed = profiles.changed_files(Path(source), build["commit_id"])
        plan = profiles.choose(p, mode, suite, changed)
        if not plan:
            raise BadProfile("không có ca nào để chạy")
        return p, build, plan

    def stop(self, number: int, reason: str) -> dict:
        run = self.store.run(number)
        if run["status"] not in LIVE:
            return {"run_id": run_name(number), "status": run["status"]}
        self.cancel[number] = reason or "Người dùng dừng"
        if run["status"] == "QUEUED":
            self.store.update("runs", number, status="CANCELLED", reason=self.cancel.pop(number), ended=now())
        elif number in self.jobs and self.jobs[number].case_task:
            self.jobs[number].case_task.cancel()
        return {"run_id": run_name(number), "status": self.store.run(number)["status"], "stopping": True}

    def _by_itself(self, project: str, files: list[str], diff: str, minutes: float) -> str:
        """A short test because these files changed."""
        return self.start(
            project,
            editors.build_id(project),
            "test",
            limits={"wall_minutes": minutes + 12},
            options={
                "wish": "",
                "because": f"{len(files)} file vừa đổi: " + ", ".join(f.split("/")[-1] for f in files[:4]),
                "devices": editors.telling(editors.Editor.open[project].devices)[:3],
                "checks": ["ui", "perf"],
                "seconds": minutes * 60,
                "changed": files[:60],
                "diff": diff,
            },
        )["run_id"]

    # ---------------------------------------------------------------- doing it

    def _lane(self, row) -> str:
        return (
            f"editor:{row['project']}"
            if row["command"].startswith('["' + editors.COMMAND)
            else "phone"
            if row["command"].startswith(f'["{touch.COMMAND}"')
            else "player"
        )

    async def _loop(self):
        while not self.ending:
            self.wake.clear()
            busy = [j.lane for j in self.jobs.values()]
            for row in self.store.all(
                "select r.id, r.project, b.command from runs r join builds b on b.id=r.build where r.status='QUEUED' order by r.id limit 50"
            ):
                lane = self._lane(row)
                if row["id"] in self.jobs or busy.count(lane) >= (self.side_by_side if lane == "player" else 1):
                    continue
                busy.append(lane)
                job = self.jobs[row["id"]] = Job(row["id"], lane)
                job.task = asyncio.create_task(self._work(job))
            await self.wake.wait()

    async def _work(self, job: Job):
        number = job.number
        try:
            await self._run(number)
        except asyncio.CancelledError:
            self._cut_off(number, "Dịch vụ dừng giữa phiên")
            raise
        except Exception as e:  # one bad job must not take the queue down
            self.store.update(
                "runs", number, status="ERROR", reason=f"{type(e).__name__}: {e}"[:400], ended=now(), step=""
            )
        finally:
            self.jobs.pop(number, None)
            self.cancel.pop(number, None)
            self.wake.set()
            self.puzzle.set()

    async def _watch(self):
        """Gives the machine back before it runs dry: other people's work is open on it too."""
        while not self.ending:
            await asyncio.sleep(WATCH)
            if self.jobs and (missing := await asyncio.to_thread(room.short, room.KEEP)):
                for number in list(self.jobs):
                    if number not in self.cancel:
                        self.stop(number, missing)

    async def _ponder(self):
        """Guesses about new failures, while games go on. The AI's own queue lets a waiting game go first."""
        while not self.ending:
            self.puzzle.clear()
            if not await self._explain_next():
                await self.puzzle.wait()

    async def _explain_next(self) -> bool:
        """The AI writes its guess about the newest unexplained failure."""
        rows = self.store.all(
            "select i.id, i.project from issues i join runs r on r.id=i.last_run where i.ai='' and i.verdict='FAIL' and i.status='open' and i.severity in ('P0','P1','P2') and i.kind in ('logic','error','perf') and r.status not in ('QUEUED','STARTING','RUNNING','RECOVERING') and r.ai_mode in ('auto','local_only') order by i.last_run desc limit 20"
        )
        row = next((r for r in rows if self._thinks(r["project"])), None)
        if row is None:
            return False
        try:
            await self.explain(row["id"])
        except asyncio.CancelledError:
            raise
        except Exception as e:  # said once on the issue, never retried by itself
            self.store.update("issues", row["id"], ai={"error": f"{type(e).__name__}: {e}"[:200], "at": now()})
        return True

    async def explain(self, issue_id: str) -> dict:
        i = self.store.one("select * from issues where id=?", issue_id)
        if i is None:
            raise KeyError(issue_id)
        i["expected"], i["observed"] = json.loads(i["expected"]), json.loads(i["observed"])
        p = profiles.load(i["project"])
        mind = self.mind(p)
        if mind.provider is None:
            raise BadProfile("AI đang tắt hoặc chưa có model")
        self.thinking = f"Đang tìm nguyên nhân của {issue_id}"
        try:
            if i["recipe"] != "{}":
                return await mind.explain(
                    p,
                    i,
                    {"text": i["title"], "source": i["spot"]},
                    json.loads(i["recipe"]).get("path") or [],
                    [],
                    [json.loads(i["spot"]).get("log", "")],
                    None,
                )
            a = self.store.one(
                "select a.id, a.folder, c.shot from attempts a join checks c on c.attempt=a.id where a.case_id=? and c.rule=? and c.verdict in ('FAIL','REVIEW') order by a.id desc limit 1",
                i["case_id"],
                i["rule"],
            )
            folder = Path(a["folder"]) if a else None
            steps, story, logs, shot = [], [], [], None
            if folder and folder.is_dir():
                replay = folder / "replay.json"
                steps = json.loads(replay.read_text("utf-8"))["steps"] if replay.exists() else []
                items = report.timeline(folder)["items"]
                story = [_line(e) for e in items if e["kind"] in ("state", "act", "result", "think")]
                logs = [
                    e.get("message", "")[:300]
                    for e in items
                    if e["kind"] == "log" and e.get("level") in ("error", "exception")
                ]
                shot = str(folder / a["shot"]) if a["shot"] and (folder / a["shot"]).exists() else None
            return await mind.explain(p, i, p.rules.get(i["rule"]) or SYSTEM_RULES[i["rule"]], steps, story, logs, shot)
        finally:
            self.thinking = ""

    def _thinks(self, project: str) -> bool:
        try:
            return self.mind(profiles.load(project)).provider is not None
        except (BadProfile, TypeError, ValueError):
            return False

    def mind(self, p, mode=None, run=None) -> Mind:
        """The AI for one project, or a Mind with no provider when it is off."""
        settings = p.data.get("ai") or {}
        try:
            return Mind(self.store, ai.provider({**settings, "mode": mode or settings.get("mode")}), run)
        except ValueError:
            return Mind(self.store, None, run)

    def _cut_off(self, number: int, why: str):
        """A run nobody finished still gets a report that says so."""
        try:
            self._stop_with(
                number,
                paths.evidence() / run_name(number),
                profiles.load(self.store.run(number)["project"]),
                "PARTIAL",
                why,
            )
        except Exception as e:  # the profile may be gone or broken by now; the status still has to be true
            self.store.update(
                "runs",
                number,
                status="PARTIAL",
                reason=f"{why}. Không ghi được báo cáo: {e}"[:400],
                ended=now(),
                step="",
            )

    def _set(self, number, **row):
        self.store.update("runs", number, **row)

    async def _run(self, number: int):
        run = self.store.run(number)
        p = profiles.load(run["project"])
        build = self.store.one("select * from builds where id=?", run["build"])
        build["command"], build["args"] = json.loads(build["command"]), json.loads(build["args"])
        folder, limits = paths.evidence() / run_name(number), run["limits"]
        self._set(number, status="STARTING", started=now(), step="Kiểm tra trước khi chạy")
        folder.mkdir(parents=True, exist_ok=True)
        editor = build["command"][0] == editors.COMMAND
        if editor:  # what is being tested is the project as it lies there now
            source = (p.data.get("source") or {}).get("path") or ""
            build |= dict(zip(("commit_id", "dirty"), await asyncio.to_thread(profiles.state_of, Path(source))))
            self.store.update("builds", build["id"], commit_id=build["commit_id"], dirty=build["dirty"])
        elif not Path(build["command"][1 if build["command"][0] == touch.COMMAND else 0]).exists():
            return self._stop_with(number, folder, p, "ERROR", "Không còn file thực thi của build")
        if missing := await asyncio.to_thread(room.short):
            return self._stop_with(number, folder, p, "ERROR", missing)
        if build["checksum"] and await asyncio.to_thread(checksum, build["command"]) != build["checksum"]:
            return self._stop_with(
                number, folder, p, "ERROR", "Build đã bị thay so với lúc đăng ký. Đăng ký lại dưới mã mới."
            )
        mind = self.mind(p, run["ai_mode"], number)
        options = run["goal"] if run["mode"] in OPTIONS else {}
        clock = self.jobs[number].clock
        if run["mode"] == "test":
            p.cases["AI-TEST"].steps = [
                {
                    "auto": {
                        k: v
                        for k, v in options.items()
                        if k
                        in (
                            "wish",
                            "devices",
                            "checks",
                            "seconds",
                            "changed",
                            "because",
                            "diff",
                            "freeze",
                            "shapes",
                            "journey",
                            "resume",
                        )
                    }
                }
            ]
            p.cases["AI-TEST"].title = (
                options.get("wish") or options.get("because") or ("AI tự test" if mind.provider else "Tự bấm thử và đo")
            )
            p.cases["AI-TEST"].device = (options.get("devices") or [""])[0]
        elif run["mode"] == "watch":
            p.cases["AI-WATCH"].steps = [{"watch": {k: v for k, v in options.items() if k in ("checks", "seconds")}}]
        elif run["mode"] == "recheck":
            p.cases["AI-RECHECK"].steps = [{"recheck": {"recipe": options["recipe"]}}]
            p.cases["AI-RECHECK"].title = options.get("title", "Test lại một lỗi")
            p.cases["AI-RECHECK"].device = options["recipe"].get("device") or (options.get("devices") or [""])[0]
        elif run["mode"] == "goal":
            goal = {
                "goal": run["goal"]["goal"],
                **({"until": run["goal"]["until"]} if run["goal"]["until"] else {}),
                "seconds": 420,
            }
            p.cases["AI-GOAL"].steps = [{"play": goal}]
            p.cases["AI-GOAL"].title = run["goal"]["goal"][:90]
        end = clock.now() + limits["wall_minutes"] * 60
        if run["mode"] == "models" or run["mode"] == "recheck" and "asset" in options.get("recipe", {}):
            return await self._models(number, p, build, folder, options, mind)
        awake = await asyncio.create_subprocess_exec("caffeinate", "-dims") if sys.platform == "darwin" else None
        status, why, memory = "COMPLETED", "", {}
        try:
            self._set(number, status="RUNNING")
            if options.get("times"):
                await repeat.reproduce(self, number, p, build, folder, mind, end, options)
            for case_id, _ in [] if options.get("times") else run["plan"]:
                case = p.cases[case_id]
                if case.skip:
                    self._skipped(number, folder, case)
                    continue
                if clock.now() >= end:
                    status, why = "PARTIAL", f"Hết {limits['wall_minutes']} phút"
                    break
                out, attempt = await self._attempt(number, p, case, build, folder, 1, "first", memory, mind, end)
                left = limits["recoveries"]
                # Losing the Player is not a result. A crash is: it keeps its verdict.
                while out.lost and not out.crashed and not out.refused and left > 0 and clock.now() < end:
                    left -= 1
                    self._set(number, status="RECOVERING", step=f"Mở lại game cho {case_id}")
                    self.store.do("update attempts set valid=0, kind='lost' where id=?", attempt)
                    out, attempt = await self._attempt(number, p, case, build, folder, 1, "first", memory, mind, end)
                    self._set(number, status="RUNNING")
                if out.refused:
                    status, why = "ERROR", out.reason
                    break
                await self._follow_up(number, p, case, build, folder, out, attempt, memory, mind, end, limits)
        except Cancelled as e:
            status, why = "CANCELLED", str(e)
        finally:
            if awake and awake.returncode is None:
                awake.terminate()
                await awake.wait()
        self._stop_with(number, folder, p, status, why)

    async def _models(self, number, p, build, folder, options, mind):
        """Everything in the project that is drawn, looked at without playing."""
        case = p.cases["MODEL-SCAN"]
        only = [options["recipe"]["asset"]] if options.get("recipe") else options.get("only")
        self._set(number, status="RUNNING", step="Chờ Unity Editor")
        where = folder / "MODEL-SCAN-1"
        where.mkdir(parents=True, exist_ok=True)
        attempt = self.store.insert(
            "attempts",
            run=number,
            case_id=case.id if run_mode(options) == "models" else "AI-RECHECK",
            n=1,
            kind="first",
            folder=str(where),
            started=now(),
        )
        job = self.jobs[number]
        try:
            editor = await editors.ready(p.id, 30)
            job.case_task = asyncio.create_task(
                editor.ask(
                    "scan",
                    120,
                    on=lambda m: self._set(number, step=f"Xem {m['done']}/{m['total']}: {str(m['at']).split('/')[-1]}"),
                    folder=str(where),
                    **({"only": only} if only else {}),
                )
            )
            answer = await job.case_task
        except asyncio.CancelledError:
            self.store.update("attempts", attempt, verdict="BLOCKED", valid=0, reason="Bị dừng", ended=now())
            if number in self.cancel:
                return self._stop_with(number, folder, p, "CANCELLED", self.cancel[number])
            raise
        except editors.NotNow as e:
            self.store.update("attempts", attempt, verdict="BLOCKED", valid=0, reason=str(e), ended=now())
            return self._stop_with(number, folder, p, "ERROR", str(e))
        finally:
            job.case_task = None
        found, shots, again = findings.of_models(answer), answer.get("shots") or [], options.get("recipe")
        eyes = bool(mind.provider and mind.provider.sharp)
        if eyes and shots and (not again or again["check"] in ("look", "size")):
            self._set(number, step=f"AI đang xem ảnh {len(shots)} model")
            job.case_task = asyncio.ensure_future(
                asyncio.gather(*(self._model_eye(mind, where, s, again) for s in shots))
            )
            try:
                for some in await job.case_task:
                    found += some if some is not None else []
                    eyes = eyes and some is not None
            except asyncio.CancelledError:
                if number not in self.cancel:
                    raise
            finally:
                job.case_task = None
        if again:
            still = [
                f
                for f in found
                if f["recipe"]["check"] == again["check"]
                and f["recipe"]["about"] == again.get("about", f["recipe"]["about"])
            ]
            blind = (
                "File này không mở được trong Editor. Nếu là scene thì mở scene đó rồi test lại"
                if answer.get("unseen")
                else "AI chưa xem được model này"
                if again["check"] in ("look", "size") and not (eyes and shots)
                else ""
            )
            if blind and not still:  # not looked at is not the same as gone
                self.store.update("attempts", attempt, verdict="BLOCKED", valid=0, reason=blind, ended=now())
                return self._stop_with(
                    number,
                    folder,
                    p,
                    "CANCELLED" if number in self.cancel else "COMPLETED",
                    self.cancel.get(number, blind),
                )
            self.store.insert(
                "checks",
                attempt=attempt,
                rule="SYS-A05",
                rule_rev=1,
                step=1,
                verdict="FAIL" if still else "PASS",
                expected={"cần": "Không còn lỗi"},
                observed={"thấy": still[0]["what"] if still else "không còn"},
                shot=None,
            )
            self.store.update("attempts", attempt, verdict="FAIL" if still else "PASS", ended=now())
            return self._stop_with(number, folder, p, "COMPLETED", "")
        findings.keep(self.store, p.id, build["id"], number, case.id, _rel(where), found)
        worst = (
            "FAIL" if any(f["sure"] and f["severity"] in ("P0", "P1") for f in found) else "REVIEW" if found else "PASS"
        )
        self.store.insert(
            "checks",
            attempt=attempt,
            rule="SYS-A03",
            rule_rev=1,
            step=1,
            verdict=worst,
            expected={},
            observed={"vấn đề": len(found)},
            shot=None,
        )
        self.store.update(
            "attempts",
            attempt,
            verdict=worst,
            ended=now(),
            data={
                "models": {k: answer.get(k) for k in ("models", "triangles", "looked", "limit", "idle")}
                | {"shots": shots}
            },
        )
        self._stop_with(
            number, folder, p, "CANCELLED" if number in self.cancel else "COMPLETED", self.cancel.get(number, "")
        )

    async def _model_eye(self, mind, where, s, again) -> list[dict] | None:
        """One model: is anything on it broken, and could it be this large in real life? None: the AI could not say."""
        pictures, name = [str(where / v) for v in s.get("views") or [s["file"]]], s["asset"].split("/")[-1]

        async def broken():
            q = await mind.inspect_model(
                pictures,
                s["asset"],
                s.get("loose") or () if max(s.get("size") or [0]) < 3.5 or again else (),
                again["question"] if again and again["fault"] != "apart" else "",
            )
            if not q or again and (q["fault"] == "apart") != (again["fault"] == "apart"):
                return []
            return [
                findings.finding(
                    "look",
                    ["model", s["asset"], q["fault"]],
                    f"Model {BROKEN[q['fault']][1]}: {name}",
                    "P2",
                    f"{q['where']}: {q['what']}",
                    {"asset": s["asset"], **findings.views(s)},
                    {
                        "asset": s["asset"],
                        "about": s["asset"],
                        "check": "look",
                        "fault": q["fault"],
                        "question": f"{q['where']}: {q['what']}",
                    },
                    sure=False,
                    expected={"cần": q["usual"]},
                    shot=s["file"],
                )
            ]

        async def sized():
            real = await mind.how_big(pictures, s["asset"]) if s.get("size") else None
            if again and (not real or again.get("placed") and not s.get("placed")):
                raise LookupError(
                    "this time nobody can say"
                )  # the scene it stood in is not open, or the AI does not know the thing any more
            return [f] if real and (f := findings.of_size(s, real)) else []

        got = await asyncio.gather(
            *(ask() for ask, check in ((broken, "look"), (sized, "size")) if not again or again["check"] == check),
            return_exceptions=True,
        )
        return (
            None
            if any(isinstance(g, Exception) for g in got) and not any(g for g in got if isinstance(g, list))
            else [f for g in got if isinstance(g, list) for f in g]
        )

    def _stop_with(self, number, folder, p, status, why):
        """The report is on disk before anyone is told the job is over."""
        with self.store.lock:  # readers wait, so nobody sees "done" without a report
            self._set(number, status=status, reason=why, ended=now(), step="")
            self._close_retest(number)
            report.write(self.store, number, folder, p)
            self._catalogue(number, folder)
        self._write_run_file(number, folder)
        repeat.after(self, number)

    def _skipped(self, number, folder, case):
        self.store.insert(
            "attempts",
            run=number,
            case_id=case.id,
            n=1,
            kind="first",
            verdict="SKIP",
            reason=case.skip,
            folder=str(folder),
            started=now(),
            ended=now(),
        )

    async def _attempt(self, number, p, case, build, folder, n, kind, memory, mind, end):
        if number in self.cancel:
            raise Cancelled(self.cancel[number])
        existing = self.store.one("select count(*) c from attempts where run=? and case_id=?", number, case.id)["c"]
        where = folder / f"{case.id}-{existing + 1}"
        attempt = self.store.insert(
            "attempts", run=number, case_id=case.id, n=n, kind=kind, folder=str(where), started=now()
        )
        clock = self.jobs[number].clock
        play = self.jobs[number].play = (touch.TouchPlay if build["command"][0] == touch.COMMAND else Play)(
            p,
            case,
            build,
            where,
            self.url,
            f"{run_name(number)}.{case.id}.{existing + 1}",
            memory,
            seed=number * 1000 + n,
            mind=mind,
            store=self.store,
            on_step=lambda text: self._set(number, step=self.jobs[number].lead + text),
            clock=clock,
        )
        seconds = max(
            5,
            min(
                max(
                    p.limits["case_minutes"],
                    120 if case.id in ("AI-TEST", "AI-WATCH") else 10 if case.group == "ai" else 0,
                )
                * 60,
                end - clock.now(),
            ),
        )
        self.jobs[number].case_task = asyncio.create_task(play.run())
        try:
            out = await _within(self.jobs[number].case_task, clock, seconds)
        except asyncio.TimeoutError:
            out = play.out
            out.verdict, out.reason = (
                verdict.of_case([c["verdict"] for c in out.checks], blocked=True),
                f"Hết {seconds:.0f} giây dành cho ca",
            )
        except asyncio.CancelledError:
            self.store.update("attempts", attempt, verdict="BLOCKED", valid=0, reason="Bị dừng giữa ca", ended=now())
            if number in self.cancel:
                raise Cancelled(self.cancel[number])
            raise
        finally:
            self.jobs[number].case_task = None
        if case.id == "AI-TEST" and (old := compare.latest(self.store, p.id, number, str(where))):
            differ = [s for s in compare.runs(compare.load(old[1]), compare.load(where)) if s["changes"]]
            out.data["changes"] = {"run": run_name(old[0]), "folder": _rel(old[1]), "screens": differ}
        for c in out.checks:
            self.store.insert(
                "checks",
                attempt=attempt,
                rule=c["rule"],
                rule_rev=c["rule_rev"],
                step=c["step"],
                verdict=c["verdict"],
                expected=c["expected"],
                observed=c["observed"],
                shot=c["shot"],
            )
        self.store.update(
            "attempts",
            attempt,
            verdict=out.verdict,
            reason=out.reason,
            valid=int(out.verdict != "BLOCKED"),
            ended=now(),
            data=out.data,
        )
        if out.findings:
            if mind:
                await findings.recognise(self.store, mind, p.id, out.findings)
            findings.keep(self.store, p.id, build["id"], number, case.id, _rel(where), out.findings)
        return out, attempt

    async def _follow_up(self, number, p, case, build, folder, out, attempt, memory, mind, end, limits):
        """A broken rule becomes an issue at once; repeats only measure how often it comes back."""
        found = [
            c
            for c in out.checks
            if c["verdict"] in ("FAIL", "REVIEW") and c["rule"] != "SYS-R09" and not c["rule"].startswith("SYS-A")
        ]
        if not found:
            return
        keys = {}
        for c in found:
            rule = p.rules.get(c["rule"]) or SYSTEM_RULES[c["rule"]]
            sign = verdict.signature(
                p.id,
                case.id,
                c["rule"],
                c["scene"],
                c["observed"] if c["verdict"] == "FAIL" and not c["rule"].startswith("SYS") else {},
            )
            issue = "iss-" + sign
            keys[issue] = (c["rule"], c["verdict"])
            evidence = [f"ev-{attempt}-{c['step']}"] if c["shot"] else []
            old = self.store.one("select id, status, evidence from issues where id=?", issue)
            if old:
                self.store.update(
                    "issues",
                    issue,
                    last_run=number,
                    build=build["id"],
                    status="open" if old["status"] == "not_seen" else old["status"],
                    evidence=json.loads(old["evidence"])[-9:] + evidence,
                )
            else:
                self.store.insert(
                    "issues",
                    id=issue,
                    project=p.id,
                    case_id=case.id,
                    rule=c["rule"],
                    severity=rule.get("severity", case.severity),
                    verdict=c["verdict"],
                    title=rule.get("broken") or rule["text"],
                    signature=sign,
                    status="open",
                    first_run=number,
                    last_run=number,
                    build=build["id"],
                    expected=c["expected"],
                    observed=c["observed"],
                    evidence=evidence,
                )
        if not any(v == "FAIL" for _, v in keys.values()):
            return
        counted, tries = 0, 0
        scratch = {k: dict(v) for k, v in memory.items()}
        while (
            counted < limits["reproduce_attempts"]
            and tries < limits["reproduce_attempts"] * 2
            and self.jobs[number].clock.now() < end
        ):
            tries += 1
            again, _ = await self._attempt(
                number,
                p,
                case,
                build,
                folder,
                tries + 1,
                "repeat",
                scratch,
                mind if any(k in AI_STEPS for step in case.steps for k in step) else None,
                end,
            )
            if again.reason and not any(c["verdict"] == "FAIL" for c in again.checks):
                continue  # did not get as far as the rule: not a valid try
            counted += 1
            for issue, (rule, _) in keys.items():
                same = any(c["rule"] == rule and c["verdict"] == "FAIL" for c in again.checks)
                self.store.do("update issues set tried=tried+1, reproduced=reproduced+? where id=?", int(same), issue)

    def _close_retest(self, number):
        run = self.store.run(number)
        if not run["parent_issue"] or run["mode"] == "recheck" and (run["goal"] or {}).get("times"):
            return  # playing it again to count says how often, never that it is fixed
        issue = self.store.one("select * from issues where id=?", run["parent_issue"])
        rule, case_id = ("SYS-A05", "AI-RECHECK") if run["mode"] == "recheck" else (issue["rule"], issue["case_id"])
        tries = self.store.all(
            "select a.verdict, c.verdict cv from attempts a left join checks c on c.attempt=a.id and c.rule=? where a.run=? and a.case_id=?",
            rule,
            number,
            case_id,
        )
        if any(t["cv"] == "FAIL" for t in tries):
            outcome = "still_there"
        elif any(t["cv"] == "PASS" and t["verdict"] == "PASS" for t in tries):
            others = self.store.all(
                "select verdict from attempts where run=? and case_id<>? and kind='first'", number, case_id
            )
            outcome = "not_seen" if all(o["verdict"] in ("PASS", "SKIP") for o in others) else "control_broken"
        else:
            outcome = "not_tested"  # could not get there: the old problem stays open
        self.store.insert("retests", issue=issue["id"], run=number, build=run["build"], outcome=outcome, at=now())
        if outcome in ("not_seen", "still_there"):
            self.store.update("issues", issue["id"], status="not_seen" if outcome == "not_seen" else "open")
        findings.log(
            self.store,
            issue["id"],
            "owl",
            {
                "not_seen": "Test lại: không còn thấy",
                "still_there": "Test lại: vẫn còn lỗi",
                "control_broken": "Test lại: hết lỗi này nhưng ca đối chứng hỏng",
                "not_tested": "Test lại: chưa tới được chỗ đó",
            }[outcome],
            run=run_name(number),
        )

    def _catalogue(self, number, folder):
        for a in self.store.all("select id, folder from attempts where run=?", number):
            shots = {
                c["shot"]: f"ev-{a['id']}-{c['step']}"
                for c in self.store.all("select shot, step from checks where attempt=? and shot is not null", a["id"])
            }
            base = Path(a["folder"])
            if base == folder or not base.is_dir():
                continue
            for f in sorted(base.iterdir()):
                if (
                    not f.is_file()
                    or f.name in ("live.jpg", "save.json", "save-shape.json")
                    or f.suffix == ".tmp"
                    or f.name.startswith("strip-")
                ):
                    continue
                kind = (
                    "image" if f.suffix in (".png", ".jpg", ".gif") else "replay" if f.name == "replay.json" else "log"
                )
                self.store.do(
                    "insert or replace into artifacts values(?,?,?,?,?,?,?)",
                    shots.get(f.name, f"ev-{a['id']}-{f.name}"),
                    number,
                    a["id"],
                    kind,
                    str(f.relative_to(paths.evidence())),
                    hashlib.sha256(f.read_bytes()).hexdigest(),
                    f.stat().st_size,
                )

    def _write_run_file(self, number, folder):
        run, build = (
            self.store.run(number),
            self.store.one("select * from builds where id=(select build from runs where id=?)", number),
        )
        hello = next(
            (
                json.loads(a["data"]).get("hello")
                for a in self.store.all("select data from attempts where run=? and data<>'{}'", number)
            ),
            None,
        )
        build.pop("command")
        (folder / "run.json").write_text(
            json.dumps(
                {
                    "run": run,
                    "build": build,
                    "player": hello,
                    "artifacts": self.store.all("select id, path, sha256, bytes from artifacts where run=?", number),
                },
                ensure_ascii=False,
                indent=1,
            ),
            "utf-8",
        )


async def _within(task: asyncio.Task, clock: Clock, seconds: float):
    """Like wait_for, on a clock that a person can stop."""
    end = clock.now() + seconds
    try:
        while not task.done():
            left = end - clock.now()
            if left <= 0:
                task.cancel()
                try:
                    return await task  # it may have been at its last step, and then its result counts
                except asyncio.CancelledError:
                    raise asyncio.TimeoutError
            await asyncio.wait({task}, timeout=0.5 if clock.held else min(left, 5))
        return task.result()
    except asyncio.CancelledError:
        if not task.done():
            task.cancel()
            await asyncio.wait({task})
        raise


def _line(e: dict) -> str:
    """One moment of a timeline, short enough to read by the dozen."""
    body = (
        e["changed"]
        if e["kind"] == "state"
        else {
            k: v
            for k, v in e.items()
            if k not in ("t", "kind", "id", "frame_id", "mono_ms", "state_rev", "timeout_ms", "ms")
        }
    )
    return f"{e['t']}s {e['kind']} {json.dumps(body, ensure_ascii=False, default=str)[:260]}"


def run_mode(options: dict) -> str:
    return "recheck" if options.get("recipe") else "models"


def _rel(folder: Path) -> str:
    return str(folder.relative_to(paths.evidence()))
