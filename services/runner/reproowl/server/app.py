"""HTTP on this machine only: /player for the game, /api for the dashboard and CLI, /mcp-api for the MCP bridge with sharing rules."""

import asyncio
import json
import os
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from reproowl import __version__, paths
from reproowl.brain import ai, journey, playbook
from reproowl.core import findings, report, room
from reproowl.core import profile as profiles
from reproowl.core.profile import BadProfile
from reproowl.core.store import LIVE, Store, now, run_name, run_number
from reproowl.play import repeat
from reproowl.play.engine import SYSTEM_RULES
from reproowl.play.player import PlayerLost, Refused, Session
from reproowl.play.scout import Scout
from reproowl.scheduler.jobs import Runner
from reproowl.scheduler.loop import Loop
from reproowl.server import claude, desk, setup
from reproowl.targets import editors, games


class Pages(StaticFiles):
    """The page itself is asked for afresh every time, so a new version shows at once. What it loads has its version in the name."""

    def file_response(self, full_path, *args, **kwargs):
        r = super().file_response(full_path, *args, **kwargs)
        if str(full_path).endswith(".html"):
            r.headers["Cache-Control"] = "no-cache"
        return r


PORT = int(os.environ.get("REPROOWL_PORT", "47800"))


class Start(BaseModel):
    project_id: str
    build_id: str
    mode: str = "regression"
    suite: list[str] | None = None
    limits: dict | None = None
    request_id: str | None = Field(None, max_length=80)
    ai_mode: str | None = None
    goal: str = Field("", max_length=400)
    until: list[str] = []


class Stop(BaseModel):
    reason: str = Field("", max_length=200)


class Reproduce(BaseModel):
    build_id: str | None = None
    attempts: int = Field(3, ge=1, le=20)


class Retest(BaseModel):
    new_build_id: str | None = None


class Forget(BaseModel):
    project_id: str
    build_id: str


class Test(BaseModel):
    """Let the AI test the game: in the open Editor when there is one, otherwise on the newest build."""

    project_id: str | None = None
    build_id: str | None = None
    wish: str = Field("", max_length=600)
    devices: list[str] = Field([], max_length=12)
    checks: list[str] = ["ui", "perf", "look"]
    minutes: float = Field(8, ge=1, le=120)
    models: bool = False
    journey: bool = False  # the whole game from front to back, over as many runs as it takes
    repeat: bool = True  # afterwards every new problem is played again: how often, by which way, with a moving picture
    watch: bool = False  # the person plays, ReproOwl only measures
    shapes: bool = True  # a build is opened again on screens of other shapes
    freeze: str = Field("auto", pattern="^(auto|always|never)$")  # stop the game while the AI thinks
    folder: str = Field("", max_length=500)


class Tell(BaseModel):
    text: str = Field(min_length=1, max_length=600)


class Prefs(BaseModel):
    project_id: str
    genre: list[str] | None = None  # empty: let the AI decide again
    auto: bool | None = None
    minutes: float = Field(4, ge=1, le=30)


class Fixed(BaseModel):
    note: str = Field("", max_length=1000)
    files: list[str] = Field([], max_length=40)
    retest: bool = True


class Note(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class Setup(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    what: str = Field(pattern="^(plugin|unplug|claude)$")


class Send(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=20)
    session: str = Field("", pattern=f"^({claude.ID}|)$")  # empty: a new conversation


class Give(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=20)
    note: str = Field("", max_length=1000)


class Turn(BaseModel):
    do: str = Field(pattern="^(insist|agree|stop|undo|loaded|test_again)$")
    note: str = Field("", max_length=1000)


class Disagree(BaseModel):
    kind: str = Field(pattern="^(not_a_bug|not_worth_it|needs_you)$")
    reason: str = Field(min_length=3, max_length=1000)


class Source(BaseModel):
    project_id: str
    path: str = Field(min_length=1, max_length=1000)


class Decision(BaseModel):
    decision: str = Field(pattern="^(bug|intended|duplicate|)$")
    note: str = Field("", max_length=500)


class Server(uvicorn.Server):
    """Ends the running job before hanging up on the Player, so a shutdown is not mistaken for a lost game."""

    async def shutdown(self, sockets=None):
        await self.config.app.state.runner.end()
        await super().shutdown(sockets)


def server(port: int = PORT) -> Server:
    return Server(
        uvicorn.Config(
            create(port), host="127.0.0.1", port=port, log_level="warning", ws_ping_interval=None, ws_max_size=4 << 20
        )
    )


def create(port: int = PORT) -> FastAPI:
    store = Store(paths.home() / "reproowl.db")
    runner = Runner(store, f"ws://127.0.0.1:{port}/player")

    @asynccontextmanager
    async def life(app):
        runner.begin()
        looping = asyncio.create_task(loop.watch())
        yield
        looping.cancel()
        await asyncio.gather(looping, return_exceptions=True)
        await runner.end()
        await ai.close_all()

    app = FastAPI(title="ReproOwl", version=__version__, lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.runner, app.state.store = runner, store
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def only_here(request: Request, call_next):
        # A web page elsewhere must not reach this through the browser, by rebinding a name or by posting blind.
        origin = request.headers.get("origin")
        if request.headers.get("host") not in hosts or origin and origin.removeprefix("http://") not in hosts:
            return JSONResponse({"detail": "only from this machine"}, 403)
        return await call_next(request)

    @app.exception_handler(KeyError)
    async def missing(_, e):
        return JSONResponse({"detail": f"không có {e.args[0]}"}, 404)

    @app.exception_handler(BadProfile)
    async def bad(_, e):
        return JSONResponse({"detail": str(e)}, 400)

    @app.websocket("/player")
    async def player(socket: WebSocket):
        await Session.serve(socket)

    @app.websocket("/editor")
    async def editor(socket: WebSocket):
        await editors.Editor.serve(socket, lambda hello: games.adopt(store, hello))

    # ---------------------------------------------------------------- shared by both doors

    def row(r):
        done = report.cases(store, r["id"])
        plan = json.loads(r["plan"]) if isinstance(r["plan"], str) else r["plan"]
        return {
            "run_id": run_name(r["id"]),
            **{
                k: r[k]
                for k in (
                    "project",
                    "build",
                    "mode",
                    "status",
                    "reason",
                    "step",
                    "ai_mode",
                    "created",
                    "started",
                    "ended",
                    "parent_issue",
                )
            },
            "goal": json.loads(r["goal"] or "{}") if isinstance(r["goal"], str) else r["goal"],
            "shot": (
                store.one(
                    "select '/files/' || path p from artifacts where run=? and kind='image' order by attempt desc, id desc limit 1",
                    r["id"],
                )
                or {}
            ).get("p"),
            "cases": [
                {
                    "id": c,
                    "why": why,
                    "verdict": done.get(c, {}).get("verdict"),
                    "attempts": len(done.get(c, {}).get("attempts", [])),
                }
                for c, why in plan
            ],
        }

    def issue_of(id_):
        i = store.one("select * from issues where id=?", id_)
        if i is None:
            raise KeyError(id_)
        for k in ("expected", "observed", "evidence", "spot", "recipe"):
            i[k] = json.loads(i[k])
        i["repro"] = json.loads(i["repro"]) if i["repro"] else None
        if i["repro"] and i["repro"].get("path") is not None:
            i["recipe"]["path"] = i["repro"]["path"]  # the shortest way known, for everyone who reads or walks it
        i["steps"] = [findings.step(s) for s in i["recipe"].get("path") or [] if "pause" not in s]
        i["log"] = [
            {**l, "data": json.loads(l["data"])}
            for l in store.all("select at, who, what, data from issue_log where issue=? order by id", id_)
        ]
        i["picture"] = (
            f"/files/{i['spot']['folder']}/{i['spot']['shot']}"
            if i["spot"].get("shot") and i["spot"].get("folder")
            else None
        )
        i["ai"] = json.loads(i["ai"]) if i["ai"] else None
        i["retests"] = [
            {**r, "run": run_name(r["run"])}
            for r in store.all("select run, build, outcome, at from retests where issue=? order by id", id_)
        ]
        i["loop"] = loop.card(id_)
        if i["loop"] and i["loop"]["stage"] == "gone" and i["status"] not in ("not_seen", "closed"):
            i["loop"] = None  # it came back since: that round is over
        i["simulated"] = bool((store.one("select fault from builds where id=?", i["build"]) or {}).get("fault"))
        i["first_run"], i["last_run"] = run_name(i["first_run"]), run_name(i["last_run"])
        return i

    def place_for(project, build=None):
        """Where to play: what was asked for, else the open Editor, else the newest build."""
        if build:
            return build
        if project in editors.Editor.open:
            return editors.build_id(project)
        b = store.one(
            "select id from builds where project=? and command not like ? order by created desc limit 1",
            project,
            f'["{editors.COMMAND}%',
        )
        if b is None:
            raise BadProfile("Mở project này trong Unity (đã cài plugin ReproOwl), hoặc build một bản QA")
        return b["id"]

    def which(body_project, folder=""):
        """The project meant: named, or the one a folder belongs to, or the only one open."""
        if body_project:
            return body_project
        for name in profiles.names():
            try:
                source = (profiles.load(name).data.get("source") or {}).get("path")
            except (BadProfile, TypeError, ValueError):
                continue
            if source and folder and (Path(folder) == Path(source) or Path(source) in Path(folder).parents):
                return name
        if len(editors.Editor.open) == 1:
            return next(iter(editors.Editor.open))
        raise BadProfile("Chưa rõ game nào. Mở đúng một project trong Unity, hoặc nói tên game.")

    def seen_by(build):
        """What the plugin in this build can do, as it said the last time it was opened."""
        row = store.one(
            "select a.data from attempts a join runs r on r.id=a.run where r.build=? and a.data like '%capabilities%' order by a.id desc limit 1",
            build,
        )
        return json.loads(row["data"])["hello"].get("capabilities") if row else None

    def test(body: Test):
        project = which(body.project_id, body.folder)
        build = place_for(project, body.build_id)
        if body.models:
            return runner.start(project, build, "models", options={"wish": body.wish})
        if body.watch:
            if not build.endswith("-editor") and "hands" not in json.dumps(seen_by(build)):
                raise BadProfile("Bản build này dùng plugin cũ. Chơi trong Unity Editor, hoặc build lại.")
            return runner.start(
                project,
                build,
                "watch",
                limits={"wall_minutes": body.minutes + 12},
                options={"checks": body.checks, "seconds": body.minutes * 60},
            )
        p = profiles.load(project)
        source, b = (
            Path((p.data.get("source") or {}).get("path") or "/nonexistent"),
            store.one("select commit_id from builds where id=?", build),
        )
        changed = profiles.changed_files(source, b["commit_id"] if b else None) if source.is_dir() else []
        minutes = body.minutes
        return runner.start(
            project,
            build,
            "test",
            limits={"wall_minutes": minutes + 12},
            options={
                "wish": body.wish.strip(),
                "devices": body.devices,
                "checks": body.checks,
                "freeze": body.freeze,
                "shapes": body.shapes and "ui" in body.checks and not body.journey,
                "repeat": body.repeat,
                "journey": body.journey,
                "resume": body.journey and journey.goes_on(store, project, build, "slots" in (seen_by(build) or [])),
                "seconds": minutes * 60,
                "changed": [c for c in changed if c.endswith((".cs", ".unity", ".prefab", ".asset", ".uxml", ".uss"))][
                    :60
                ],
            },
        )

    def prompt_for(ids):
        """What Claude Code is told. Short: the rest it fetches itself, so nothing is outdated by the time it reads."""
        issues = [issue_of(i) for i in ids]
        return (
            "Sửa "
            + (f"{len(issues)} lỗi" if len(issues) > 1 else "lỗi")
            + " do ReproOwl tìm được trong game này.\n\n"
            + "\n\n".join(findings.brief(i)[:1500] for i in issues[:8])
            + "\n\nDùng tool qa_problem để xem ảnh và chi tiết từng lỗi. Tìm nguyên nhân trong code hoặc scene rồi sửa. Khi sửa xong từng lỗi, gọi qa_fixed với mã lỗi và ghi ngắn gọn đã sửa gì; ReproOwl sẽ tự test lại. Nếu xem code thấy đó không phải lỗi, không đáng sửa, hoặc cần tôi quyết thì đừng sửa, gọi qa_disagree với lý do."
        )

    def again(id_, build=None, attempts=None):
        i = issue_of(id_)
        if i["recipe"]:
            # to happen again it has to be the build it was seen in, not the newest, which may be the repaired one
            seen = (
                attempts
                and not build
                and i["project"] not in editors.Editor.open
                and store.one(
                    "select id from builds where id=? and command not like ?", i["build"], f'["{editors.COMMAND}%'
                )
            )
            here = place_for(i["project"], build or (seen and seen["id"]))
            return repeat.begin(runner, i, here, attempts or 0)
        p = profiles.load(i["project"])
        case = p.cases.get(i["case_id"])
        if case is None:
            raise BadProfile(f"ca {i['case_id']} không còn trong hồ sơ")
        # Its controls always come along: a fix that breaks the plain way through is not a fix.
        suite = [i["case_id"], *[c.id for c in p.cases.values() if attempts is None and c.id in case.controls]]
        return runner.start(
            i["project"],
            place_for(i["project"], build or None),
            "regression",
            suite,
            {"reproduce_attempts": attempts} if attempts else None,
            parent_issue=id_,
        )

    loop = Loop(store, issue_of, again)

    # ---------------------------------------------------------------- dashboard and CLI
    # What touches the queue is async: it has to run on the queue's own loop.

    @app.get("/api/health")
    def health():
        return {
            "ok": True,
            "version": __version__,
            "short": room.short(),
            "current": run_name(runner.current) if runner.current else None,
            "running": [run_name(n) for n in sorted(runner.jobs)],
        }

    @app.get("/api/editors")
    def open_editors():
        return [{"project": k, "build": editors.build_id(k), **e.card()} for k, e in editors.Editor.open.items()]

    @app.get("/api/window")
    def window(project: str):
        """All that the window inside Unity shows, in one small answer."""
        try:
            model = ai.load("local").status()
        except ValueError:
            model = {"state": "missing"}
        jobs = [j for j in live() if j["project"] == project]
        waiting = store.one("select count(*) c from runs where project=? and status='QUEUED'", project)["c"]
        last = store.one(
            "select id, status, reason from runs where project=? and status not in ('QUEUED','STARTING','RUNNING','RECOVERING') order by id desc limit 1",
            project,
        )
        return {
            "ai": {k: model.get(k) for k in ("state", "model", "images", "error")},
            "live": [
                {k: j[k] for k in ("run_id", "step", "title", "screens", "editor")}
                | {
                    "thoughts": [{k: t.get(k) for k in ("why", "do")} for t in j["thoughts"][-5:]],
                    "found": len(j["found"]),
                }
                for j in jobs
            ],
            "queued": waiting,
            "last": {**last, "id": run_name(last["id"])} if last else None,
            "problems": [
                card(issue_of(i["id"]))
                for i in store.all(
                    "select id from issues where project=? and status in ('open','sent','fixed') order by severity, last_run desc limit 60",
                    project,
                )
            ],
            "suggested": editors.telling(editors.Editor.open[project].devices)
            if project in editors.Editor.open
            else [],
        }

    @app.post("/api/test")
    async def start_test(body: Test):
        return test(body)

    @app.get("/api/setup")
    def setup_about():
        return setup.about()

    @app.post("/api/setup")
    def setup_apply(body: Setup):
        return setup.apply(body.path, body.what)

    @app.get("/api/projects")
    def projects():
        result = []
        for name in profiles.names():
            try:
                p = profiles.load(name)
            except (BadProfile, TypeError, ValueError) as e:
                result.append({"id": name, "error": str(e)})
                continue
            result.append(
                {
                    "id": p.id,
                    "title": p.data.get("title", p.id),
                    "about": p.data.get("about") or "",
                    "source": (p.data.get("source") or {}).get("path") or "",
                    "rev": p.rev,
                    "limits": p.limits,
                    "ai": (p.data.get("ai") or {}).get("mode") or "off",
                    "sharing": p.sharing(),
                    "suite": p.data.get("suite") or [],
                    "learned": store.one("select at from knowledge where project=?", p.id) is not None,
                    "open_problems": store.one(
                        "select count(*) c from issues where project=? and status in ('open','sent')", p.id
                    )["c"],
                    "drafts": store.one("select count(*) c from drafts where project=? and status='new'", p.id)["c"],
                    "cases": [
                        {
                            "id": c.id,
                            "title": c.title,
                            "why": c.why,
                            "skip": c.skip,
                            "replaces": c.replaces,
                            "group": c.group,
                            "controls": c.controls,
                            "steps": len(c.steps),
                            "ai": any(k in ("play", "look") for s in c.steps for k in s),
                        }
                        for c in p.cases.values()
                        if c.group != "ai"
                    ],
                    "rules": [{"id": k, **v} for k, v in p.rules.items()],
                    "builds": [
                        {
                            **{k: b[k] for k in ("id", "commit_id", "dirty", "fault", "note", "created")},
                            "phone": ""
                            if not b["command"].startswith('["phone"')
                            else "android"
                            if b["command"].endswith('.apk"]')
                            else "ios",
                        }
                        for b in store.all("select * from builds where project=? order by created desc", p.id)
                    ],
                    "evidence_bytes": store.one(
                        "select coalesce(sum(a.bytes), 0) b from artifacts a join runs r on r.id=a.run where r.project=?",
                        p.id,
                    )["b"],
                    "free_bytes": shutil.disk_usage(paths.home()).free,
                }
            )
        return result

    @app.get("/api/plan")
    def plan(project: str, build: str, mode: str = "regression", suite: str = ""):
        """What a run would do, and what it could not, before spending any time on it."""
        p, b, chosen = runner.plan(project, build, mode, [s for s in suite.split(",") if s] or None)
        can = seen_by(build)
        return {
            "known": can,
            "cases": [
                {
                    "id": c,
                    "title": p.cases[c].title,
                    "why": why,
                    "skip": p.cases[c].skip,
                    "missing": [n for n in p.cases[c].needs if can is not None and n not in can],
                }
                for c, why in chosen
            ],
        }

    @app.get("/api/skills")
    def skills():
        used = {}
        for name in profiles.names():
            try:
                for c in profiles.load(name).cases.values():
                    used.setdefault(c.skill, []).append(
                        {"project": name, "id": c.id, "title": c.title, "control": ", ".join(c.controls)}
                    )
            except (BadProfile, TypeError, ValueError):
                continue
        return [{**s, "cases": used.get(s["skill_id"], [])} for s in profiles.skills()]

    @app.get("/api/routes")
    def routes(project: str):
        labels = {r["key"]: r["label"] for r in store.all("select key, label from places where project=?", project)}
        result = []
        for b in store.all(
            "select build, epoch, count(distinct source) places, count(*) routes, sum(count) moves from routes where project=? group by build, epoch order by build, epoch desc",
            project,
        ):
            rows = store.all(
                "select source, action, target, count from routes where project=? and build=? and epoch=? order by count desc limit 300",
                project,
                b["build"],
                b["epoch"],
            )
            result.append(
                {
                    **b,
                    "current": b["epoch"] == store.epoch(project, b["build"]),
                    "rows": [
                        {
                            **r,
                            "source": labels.get(r["source"], r["source"]),
                            "target": labels.get(r["target"], r["target"]),
                            "moved": r["source"] != r["target"],
                        }
                        for r in rows
                    ],
                }
            )
        return result

    @app.post("/api/routes/forget")
    def forget(body: Forget):
        store.insert(
            "epochs",
            project=body.project_id,
            build=body.build_id,
            epoch=store.epoch(body.project_id, body.build_id) + 1,
            at=now(),
        )
        return {"ok": True}

    @app.get("/api/attempts/{id_}/timeline")
    def timeline(id_: int):
        a = store.one("select * from attempts where id=?", id_)
        if a is None:
            raise KeyError(f"lượt {id_}")
        folder = Path(a["folder"])
        return {
            "attempt": id_,
            "run_id": run_name(a["run"]),
            "case": a["case_id"],
            "verdict": a["verdict"],
            "kind": a["kind"],
            "folder": str(folder.relative_to(paths.evidence())),
            **report.timeline(folder),
        }

    @app.post("/api/runs")
    async def start(body: Start):
        return runner.start(
            body.project_id,
            body.build_id,
            body.mode,
            body.suite,
            body.limits,
            body.request_id,
            body.ai_mode,
            goal={"goal": body.goal, "until": body.until},
        )

    @app.get("/api/runs")
    def runs(limit: int = 50):
        return [row(r) for r in store.all("select * from runs order by id desc limit ?", max(1, min(limit, 200)))]

    @app.get("/api/runs/{name}")
    def run(name: str):
        number = run_number(name)
        r = store.run(number)
        attempts = {}
        for case, entry in report.cases(store, number).items():
            attempts[case] = [
                {
                    **{
                        k: a[k] for k in ("id", "n", "kind", "verdict", "reason", "valid", "started", "ended", "checks")
                    },
                    "folder": str(Path(a["folder"]).relative_to(paths.evidence())),
                    "data": {
                        k: a["data"].get(k)
                        for k in (
                            "ai",
                            "perf",
                            "actions",
                            "seq_gaps",
                            "errors_logged",
                            "launches",
                            "seed",
                            "summary",
                            "missions",
                            "screens",
                            "around",
                            "levels",
                            "phone",
                            "eyes",
                            "unlooked",
                            "shots",
                            "mishaps",
                            "models",
                            "changes",
                        )
                    },
                }
                for a in entry["attempts"]
            ]
        try:
            rules = {**SYSTEM_RULES, **profiles.load(r["project"]).rules}
        except (BadProfile, TypeError, ValueError):
            rules = SYSTEM_RULES
        for tries in attempts.values():
            for c in (c for a in tries for c in a["checks"]):
                c["text"] = rules.get(c["rule"], {}).get("text", "")
        s = report.summary(store, number)
        return {
            **row(r),
            "limits": r["limits"],
            "summary": s,
            "found": [
                {
                    k: i[k]
                    for k in ("id", "title", "severity", "kind", "verdict", "status", "observed", "picture", "spot")
                }
                for i in (
                    issue_of(x["id"])
                    for x in store.all(
                        "select id from issues where last_run=? and recipe<>'{}' order by severity, id", number
                    )
                )
            ],
            "advice": report.advice(s) if r["status"] not in LIVE else "",
            "attempts": attempts,
        }

    @app.get("/api/runs/{name}/report", response_class=PlainTextResponse)
    def report_file(name: str):
        file = paths.evidence() / run_name(run_number(name)) / "report.md"
        if not file.exists():
            raise KeyError(f"báo cáo của {name}")
        return file.read_text("utf-8")

    @app.post("/api/runs/{name}/stop")
    async def stop(name: str, body: Stop):
        return runner.stop(run_number(name), body.reason)

    @app.get("/api/live")
    def live():
        result = []
        for number, job in sorted(runner.jobs.items()):
            run, play = store.run(number), job.play
            s = play.session if play else None
            picture = s.folder / "live.jpg" if s else None
            result.append(
                {
                    "run_id": run_name(number),
                    "project": run["project"],
                    "build": run["build"],
                    "mode": run["mode"],
                    "editor": job.lane.startswith("editor"),
                    "step": run["step"],
                    "status": run["status"],
                    "started": run["started"],
                    "title": run["goal"].get("wish") or run["goal"].get("goal") or run["goal"].get("title") or "",
                    "thoughts": play.thoughts[-14:] if play else [],
                    "facts": s.facts if s and s.state else {},
                    "perf": s.perf[-1] if s and s.perf else None,
                    "heard": round(time.monotonic() - s.heard, 1) if s else None,
                    "found": [
                        {"title": f["title"], "severity": f["severity"], "kind": f["kind"], "sure": f["sure"]}
                        for f in getattr(play, "found", {}).values()
                    ]
                    if play and play.testing
                    else [],
                    "talk": play.talk[-12:] if play else [],
                    "held": job.clock.held,
                    "hands": play.hands if play else "owl",
                    "frozen": bool(play and play.frozen),
                    "froze": play.froze if play else 0,
                    "ai": bool(play and play.mind and play.mind.provider),
                    "can": [c for c in ("freeze", "hands") if play and play._can(c)],
                    "steers": run["mode"] in ("test", "learn", "goal"),
                    "screens": len(getattr(play, "places_swept", ())) if play else 0,
                    **(play.watched() if isinstance(play, Scout) else {"lanes": [], "level": None, "wall": []}),
                    "picture": f"/files/{picture.relative_to(paths.evidence())}"
                    if picture and picture.exists()
                    else None,
                }
            )
        return result

    def playing(name):
        job = runner.jobs.get(run_number(name))
        if (
            job is None
            or job.play is None
            or job.play.session is None
            or not job.play.session.facts
            and not job.play.session.state
        ):
            raise BadProfile("Phiên này chưa chạy hoặc đã xong")
        return job.play

    @app.post("/api/runs/{name}/tell")
    async def tell(name: str, body: Tell):
        play = playing(name)
        if play.mind is None or play.mind.provider is None:
            raise BadProfile("Phiên này đang chạy không có AI nên không nghe được lời nhắn")
        await play.tell(body.text.strip())
        return {"ok": True}

    @app.post("/api/runs/{name}/steer/{what}")
    async def steer(name: str, what: str):
        """hold: stop the clock and the game. go: carry on, and take the controls back. hands: the person plays. finish: end now, keep the results."""
        if what not in ("hold", "go", "hands", "finish"):
            raise KeyError(what)
        play = playing(name)
        if what == "hands" and not play._can("hands"):
            raise BadProfile("Plugin trong game này là bản cũ, chưa cho bạn chơi chen vào được")
        try:
            await {"hold": play.hold, "go": play.go, "hands": play.give, "finish": play.finish}[what]()
        except (PlayerLost, Refused) as e:
            raise BadProfile(f"Game không nhận lệnh: {e}")
        return {"ok": True}

    @app.get("/api/coverage")
    def coverage(project: str):
        """The tester's cards for this kind of game, and what came of each."""
        p = profiles.load(project)
        said = store.pref(p.id, "genre") or p.data.get("genre") or []
        kinds = [said] if isinstance(said, str) else said
        return {
            "kinds": kinds,
            "genres": [
                {"id": k, "title": playbook.books()[k]["title"], "cards": len(playbook.books()[k]["cards"])}
                for k in playbook.genres()
            ],
            "auto": runner.auto.about(p.id),
            "cards": [
                {
                    **c,
                    "last": {**c["last"], "run": run_name(c["last"]["run"]) if c["last"]["run"] else None}
                    if c["last"]
                    else None,
                }
                for c in playbook.coverage(store, p.id, kinds)
            ],
        }

    @app.post("/api/prefs")
    def prefs(body: Prefs):
        p = profiles.load(body.project_id)
        if body.genre is not None:
            if unknown := [g for g in body.genre if g not in playbook.genres()]:
                raise BadProfile(f"không có thể loại {unknown[0]}")
            store.pref(p.id, "genre", body.genre[:3] or None)
        if body.auto is not None:
            runner.auto.turn(p.id, body.auto, body.minutes)
        return coverage(p.id)

    @app.get("/api/issues")
    def all_issues(project: str | None = None):
        return [
            issue_of(i["id"])
            for i in store.all(
                "select id from issues where ? is null or project=? order by severity, last_run desc", project, project
            )
        ]

    @app.get("/api/issues/{id_}")
    def one_issue(id_: str):
        i = issue_of(id_)
        return {**i, "brief": findings.brief(i)}

    @app.post("/api/issues/{id_}/note")
    def note(id_: str, body: Note):
        issue_of(id_)
        findings.log(store, id_, "you", body.text)
        return issue_of(id_)

    @app.post("/api/issues/{id_}/show")
    async def show(id_: str):
        """Selects the thing in the open Editor."""
        i = issue_of(id_)
        e = editors.Editor.open.get(i["project"])
        if e is None:
            raise BadProfile("Unity Editor của game này chưa mở")
        await e.say("open", asset=i["spot"].get("asset") or "", object=i["spot"].get("object") or "")
        return {"ok": True}

    def folder_of(project):
        return (profiles.load(project).data.get("source") or {}).get("path") or ""

    @app.post("/api/send")
    def send(body: Send):
        """Hands problems to Claude Code: a ready message, and a link that opens it in VS Code."""
        shared(issue_of(body.ids[0])["project"])
        text, folder = prompt_for(body.ids), folder_of(issue_of(body.ids[0])["project"])
        if body.session and body.session not in {x["id"] for x in claude.sessions(folder)}:
            raise BadProfile("Phiên Claude này không thuộc game đang chọn")
        for id_ in body.ids:
            store.update("issues", id_, status="sent")
            findings.log(store, id_, "you", "Giao cho Claude Code")
        return {
            "prompt": text,
            "link": claude.link(text, body.session),
            "opened": claude.hand(folder, text, body.session),
        }

    @app.post("/api/loop")
    async def give(body: Give):
        """Claude Code fixes or disagrees, and ReproOwl plays it again, until it is gone or a person has to decide."""
        for id_ in body.ids:
            shared(issue_of(id_)["project"])
        for id_ in body.ids:
            loop.start(id_, body.note.strip())
        return [loop.card(id_) for id_ in body.ids]

    @app.post("/api/issues/{id_}/loop")
    async def turn(id_: str, body: Turn):
        if body.do == "agree":
            loop.must(id_)
            loop.move(id_, "stopped", "Bạn đồng ý với Claude")
            return decide(id_, Decision(decision="intended", note=body.note[:500]))
        getattr(loop, body.do)(id_, *([body.note.strip()] if body.do == "insist" else []))
        return issue_of(id_)

    @app.post("/api/source")
    def set_source(body: Source):
        """Where the code of a game is, for a game that came as a finished build."""
        return games.set_source(body.project_id, body.path)

    @app.get("/api/sessions")
    def sessions(project: str):
        return claude.sessions(folder_of(project))

    def fixed_(id_, body: Fixed, who):
        issue_of(id_)  # an unknown id is refused before anything is written
        store.update("issues", id_, status="fixed")
        findings.log(store, id_, who, body.note or "Đã sửa", files=body.files)
        if not body.retest:
            return {"issue_id": id_, "status": "fixed"}
        try:
            return {"issue_id": id_, "status": "fixed", "retest": again(id_)["run_id"]}
        except BadProfile as e:
            return {"issue_id": id_, "status": "fixed", "retest": None, "why": str(e)}

    @app.post("/api/issues/{id_}/fixed")
    async def fixed(id_: str, body: Fixed):
        return fixed_(id_, body, "you")

    @app.post("/api/issues/{id_}/reproduce")
    async def reproduce(id_: str, body: Reproduce):
        return again(id_, body.build_id, body.attempts)

    @app.post("/api/issues/{id_}/retest")
    async def retest(id_: str, body: Retest):
        return again(id_, body.new_build_id)

    @app.post("/api/issues/{id_}/decision")
    def decide(id_: str, body: Decision):
        i = issue_of(id_)
        store.update(
            "issues",
            id_,
            decision=json.dumps(
                {"decision": body.decision, "note": body.note, "at": now(), "build": i["build"]}, ensure_ascii=False
            )
            if body.decision
            else "",
            status="closed"
            if body.decision in ("intended", "duplicate")
            else "not_seen"
            if i["retests"] and i["retests"][-1]["outcome"] == "not_seen"
            else "open",
        )
        findings.log(
            store,
            id_,
            "you",
            {
                "bug": "Xác nhận là lỗi",
                "intended": "Đóng: đúng ý đồ",
                "duplicate": "Đóng: trùng lỗi khác",
                "": "Mở lại",
            }[body.decision]
            + (f". {body.note}" if body.note else ""),
        )
        return issue_of(id_)

    @app.get("/api/issues/{id_}/ticket", response_class=PlainTextResponse)
    def ticket(id_: str):
        i = issue_of(id_)
        if i["recipe"]:
            return f"# {i['title']}\n\n{findings.brief(i)}\n"
        p = profiles.load(i["project"])
        a = store.one(
            "select folder from attempts where run=? and case_id=? and verdict='FAIL' order by id limit 1",
            run_number(i["last_run"]),
            i["case_id"],
        )
        file = Path(a["folder"]) / "replay.json" if a else None
        return report.ticket(
            i,
            p.rules.get(i["rule"]) or SYSTEM_RULES[i["rule"]],
            json.loads(file.read_text("utf-8")) if file and file.exists() else None,
        )

    @app.get("/files/{path:path}")
    def file(path: str):
        root = paths.evidence().resolve()
        target = (root / path).resolve()
        if not target.is_relative_to(root) or not target.is_file() or target.name == "save.json":
            raise KeyError(path)
        return FileResponse(target, headers={"Cache-Control": "no-store"} if target.name == "live.jpg" else None)

    # ---------------------------------------------------------------- MCP: only what the project's owner shares

    def shared(project, what="report"):
        sharing = profiles.load(project).sharing()
        if sharing["report"] == "off":
            raise HTTPException(403, f"Chia sẻ báo cáo của {project} đang tắt (mcp.report_sharing trong profile.yaml)")
        if what == "media" and not sharing["media"]:
            raise HTTPException(403, f"Chia sẻ ảnh và log của {project} đang tắt (mcp.share_media trong profile.yaml)")

    def shared_run(name, what="report"):
        number = run_number(name)
        shared(store.run(number)["project"], what)
        return number

    def card(i):
        return {
            "id": i["id"],
            "title": i["title"],
            "severity": i["severity"],
            "kind": i["kind"],
            "sure": i["verdict"] == "FAIL",
            "status": i["status"],
            "loop": {k: i["loop"][k] for k in ("stage", "says", "said", "asking", "working")} if i["loop"] else None,
            "seen_in": i["last_run"],
            "where": i["spot"].get("asset") or i["spot"].get("object") or i["spot"].get("screen") or "",
        }

    @app.get("/mcp-api/projects")
    def m_projects(folder: str = ""):
        result = []
        for name in profiles.names():
            try:
                p = profiles.load(name)
            except (BadProfile, TypeError, ValueError):
                continue
            if p.sharing()["report"] == "off":
                continue
            e = editors.Editor.open.get(name)
            result.append(
                {
                    "project_id": name,
                    "title": p.data.get("title", name),
                    "path": (p.data.get("source") or {}).get("path"),
                    "editor": e.state if e else "closed",
                    "compile_errors": e.errors if e else "",
                    "open_problems": store.one(
                        "select count(*) c from issues where project=? and status in ('open','sent')", name
                    )["c"],
                }
            )
        here = None
        try:
            here = which(None, folder)
        except BadProfile:
            pass
        return {"projects": result, "here": here}

    @app.post("/mcp-api/test")
    async def m_test(body: Test):
        shared(which(body.project_id, body.folder))
        return test(body)

    @app.get("/mcp-api/problems")
    def m_problems(project_id: str | None = None, folder: str = "", status: str = "open"):
        project = which(project_id, folder)
        shared(project)
        wanted = {
            "open": ("open", "sent"),
            "fixed": ("fixed",),
            "done": ("not_seen", "closed"),
            "all": findings.SEEN,
        }.get(status, ("open", "sent"))
        rows = store.all(
            f"select id from issues where project=? and status in ({','.join('?' * len(wanted))}) order by severity, last_run desc limit 60",
            project,
            *wanted,
        )
        return {"project_id": project, "problems": [card(issue_of(x["id"])) for x in rows]}

    @app.get("/mcp-api/problem/{id_}")
    def m_problem(id_: str):
        i = issue_of(id_)
        shared(i["project"])
        p = profiles.load(i["project"])
        pictures = (
            [str(paths.evidence() / i["spot"]["folder"] / i["spot"]["shot"])]
            if p.sharing()["media"] and i["picture"]
            else []
        )
        return {
            **card(i),
            "details": findings.brief(i),
            "measured": i["spot"].get("measure") or {},
            "places": i["spot"].get("places") or [],
            "expected": i["expected"],
            "pictures": pictures,
            "project_path": (p.data.get("source") or {}).get("path"),
            "history": [f"{l['at'][:16]} {l['who']}: {l['what']}" for l in i["log"]],
            "ai_guess": {k: i["ai"][k] for k in ("summary", "causes", "next")}
            if (i["ai"] or {}).get("causes")
            else None,
        }

    @app.post("/mcp-api/problem/{id_}/fixed")
    async def m_fixed(id_: str, body: Fixed):
        shared(issue_of(id_)["project"])
        return fixed_(id_, body, "claude")

    @app.post("/mcp-api/problem/{id_}/disagree")
    async def m_disagree(id_: str, body: Disagree):
        shared(issue_of(id_)["project"])
        loop.object(id_, body.kind, body.reason)
        return {"ok": True, "next": "The developer sees this and decides. Leave the code of this problem as it is."}

    @app.post("/mcp-api/problem/{id_}/note")
    def m_note(id_: str, body: Note):
        shared(issue_of(id_)["project"])
        findings.log(store, id_, "claude", body.text)
        return {"ok": True}

    @app.post("/mcp-api/start")
    async def m_start(body: Start):
        shared(body.project_id)
        return runner.start(
            body.project_id,
            body.build_id,
            body.mode,
            body.suite,
            body.limits,
            body.request_id,
            body.ai_mode,
            goal={"goal": body.goal, "until": body.until},
        )

    @app.get("/mcp-api/knowledge")
    def m_knowledge(project_id: str):
        """What the AI learned by playing, and which cases exist: enough to decide what to ask for."""
        shared(project_id)
        p = profiles.load(project_id)
        k = store.one("select data from knowledge where project=?", project_id)
        known = json.loads(k["data"]) if k else {}
        return {
            "project_id": project_id,
            "title": p.data.get("title", project_id),
            "about": p.data.get("about") or known.get("about", ""),
            "how_to_play": known.get("loop", ""),
            "screens": known.get("screens", []),
            "risks": known.get("risks", []),
            "lessons": [
                x["text"]
                for x in store.all(
                    "select text from lessons where project=? and dropped=0 order by seen desc, id desc limit 20",
                    project_id,
                )
            ],
            "facts": sorted(k for k in desk.names_of(store, p) if not k.startswith("text."))[:80],
            "cases": [{"id": c.id, "title": c.title} for c in p.cases.values() if c.group != "ai" and not c.skip],
            "builds": [
                b["id"]
                for b in store.all("select id from builds where project=? order by created desc limit 10", project_id)
            ],
        }

    @app.get("/mcp-api/status/{name}")
    def m_status(name: str, cursor: int = 0):
        number = shared_run(name)
        r = row(store.run(number))
        news = store.all(
            "select id, case_id, kind, verdict, ended from attempts where run=? and id>? and verdict is not null order by id",
            number,
            cursor,
        )
        return {k: r[k] for k in ("run_id", "build", "status", "reason", "step", "cases")} | {
            "new": news,
            "cursor": news[-1]["id"] if news else cursor,
        }

    @app.get("/mcp-api/runs")
    def m_runs(project_id: str, build_id: str | None = None, before: int | None = None):
        shared(project_id)
        rows = store.all(
            "select r.*, b.commit_id, b.fault from runs r join builds b on b.id=r.build where r.project=? and (? is null or r.build=?) and (? is null or r.id<?) order by r.id desc limit 20",
            project_id,
            build_id,
            build_id,
            before,
            before,
        )
        return {
            "runs": [
                {
                    "run_id": run_name(r["id"]),
                    "build_id": r["build"],
                    "commit": r["commit_id"],
                    "simulated_fault": r["fault"],
                    "status": r["status"],
                    "mode": r["mode"],
                    "cases": [c for c, _ in json.loads(r["plan"])],
                    "created": r["created"],
                }
                for r in rows
            ],
            "cursor": rows[-1]["id"] if len(rows) == 20 else None,
        }

    @app.get("/mcp-api/report/{name}")
    def m_report(name: str, view: str = "summary"):
        number = shared_run(name)
        s = report.summary(store, number)
        s["advice"] = report.advice(s) if s["status"] not in LIVE else "Phiên chưa xong."
        if view == "full":
            if profiles.load(s["project_id"]).sharing()["report"] != "full":
                raise HTTPException(403, "Hồ sơ chỉ cho chia sẻ bản tóm tắt")
            s["report"] = report_file(name)
        return s

    @app.get("/mcp-api/bugs/{name}")
    def m_bugs(name: str, severity: str | None = None, include_review: bool = False):
        s = report.summary(store, shared_run(name))
        return {
            "run_id": name,
            "issues": [
                i
                for i in s["issues"]
                if (include_review or i["verdict"] == "FAIL") and (severity is None or i["severity"] == severity)
            ],
        }

    @app.get("/mcp-api/evidence/{issue_id}")
    def m_evidence(issue_id: str, kind: str = "manifest", limit: int = 20):
        i = issue_of(issue_id)
        shared(i["project"])
        attempts = store.all(
            "select id, run, folder from attempts where case_id=? and run=? order by id",
            i["case_id"],
            run_number(i["last_run"]),
        )
        items = store.all(
            f"select id, kind, path, sha256, bytes from artifacts where attempt in ({','.join('?' * len(attempts)) or 'null'}) order by id",
            *[a["id"] for a in attempts],
        )
        if kind == "manifest":
            return {
                "issue_id": issue_id,
                "items": [{k: x[k] for k in ("id", "kind", "bytes", "sha256")} for x in items][
                    : max(1, min(limit, 100))
                ],
            }
        if kind == "replay":
            f = next((x for x in items if x["kind"] == "replay"), None)
            if f is None:
                raise KeyError("replay")
            replay = json.loads((paths.evidence() / f["path"]).read_text("utf-8"))
            return {
                "issue_id": issue_id,
                "replay": {
                    k: replay[k] for k in ("case", "build", "fault", "seed", "start", "steps", "verdict", "rules")
                },
            }
        shared(i["project"], "media")
        if kind == "images":
            return {
                "issue_id": issue_id,
                "images": [str(paths.evidence() / x["path"]) for x in items if x["kind"] == "image"][
                    : max(1, min(limit, 20))
                ],
            }
        raise BadProfile("kind là manifest, replay hoặc images")

    @app.post("/mcp-api/reproduce/{issue_id}")
    async def m_reproduce(issue_id: str, body: Reproduce):
        shared(issue_of(issue_id)["project"])
        return again(issue_id, body.build_id, body.attempts)

    @app.post("/mcp-api/retest/{issue_id}")
    async def m_retest(issue_id: str, body: Retest):
        shared(issue_of(issue_id)["project"])
        return again(issue_id, body.new_build_id)

    @app.post("/mcp-api/tell/{name}")
    async def m_tell(name: str, body: Tell):
        shared_run(name)
        return await tell(name, body)

    @app.post("/mcp-api/stop/{name}")
    async def m_stop(name: str, body: Stop):
        return runner.stop(shared_run(name), body.reason)

    desk.mount(app, store, runner)
    ui = Path(os.environ.get("REPROOWL_UI", paths.ROOT / "apps/desktop/dist"))
    if ui.is_dir():
        app.mount("/", Pages(directory=ui, html=True))
    return app
