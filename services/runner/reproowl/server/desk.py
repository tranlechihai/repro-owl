"""The part of the API where people and the AI work together: asking in plain words, what it learned, drafts to approve, adding a game, the model itself."""

import asyncio
import json
import re
import threading
from pathlib import Path

import yaml
from fastapi import FastAPI
from pydantic import BaseModel, Field

from reproowl.brain import ai, journey
from reproowl.brain.mind import case_from, recent_lines
from reproowl.core import profile as profiles
from reproowl.core.profile import BadProfile
from reproowl.core.store import now, run_name, run_number
from reproowl.targets import bundle, games

TASKS = {
    "play": "Chơi",
    "reflect": "Rút kinh nghiệm",
    "look": "Nhìn ảnh",
    "learn": "Tìm hiểu game",
    "write": "Viết ca",
    "explain": "Tìm nguyên nhân",
    "plan": "Hiểu yêu cầu",
    "answer": "Trả lời câu hỏi",
    "advise": "Xem lại cách chơi",
    "charter": "Chọn điều đáng thử",
    "judge": "Xét nghi ngờ",
    "sum": "Viết kết quả",
    "hear": "Nghe bạn nói",
    "point": "Chỉ chỗ bấm",
    "drag": "Kéo quân",
    "kind": "Đoán thể loại",
}


class Ask(BaseModel):
    project_id: str
    build_id: str | None = None
    wish: str = Field(min_length=2, max_length=1000)


class Write(BaseModel):
    project_id: str
    wish: str = Field("", max_length=1000)
    material: str = Field("", max_length=60000)


class Draw(BaseModel):
    project_id: str


class Approve(BaseModel):
    """What the reviewer changed, if anything."""

    title: str | None = Field(None, max_length=120)
    severity: str | None = Field(None, pattern="^P[0-3]$")
    rule: str | None = Field(None, max_length=400)
    broken: str | None = Field(None, max_length=200)
    goal: str | None = Field(None, max_length=400)
    expect: list[str] | None = None
    reached_when: list[str] | None = None


class Game(BaseModel):
    path: str = Field(max_length=500)
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    title: str = Field("", max_length=60)
    drop: list[str] = []


class Bundle(BaseModel):
    """A finished build: an .apk, an .ipa, or an iOS .app."""

    path: str = Field(min_length=2, max_length=600)
    project: str = Field("", pattern=r"^[a-z0-9_-]{0,40}$")


class Build(BaseModel):
    name: str = Field("", pattern=r"^[A-Za-z0-9_.-]{0,40}$")
    note: str = Field("", max_length=200)


class Connect(BaseModel):
    url: str = Field(min_length=4, max_length=300)
    key: str | None = Field(None, max_length=400)  # None keeps the one already given
    model: str = Field("", max_length=200)
    slots: int | None = Field(None, ge=1, le=16)
    outside: bool = False


def tested(store, p, build) -> dict:
    """What was really measured on a build, from the database: shown beside the AI's words so they can be checked."""
    last = {}
    for a in store.all(
        "select a.case_id, a.verdict, a.run from attempts a join runs r on r.id=a.run where r.project=? and r.build=? and a.kind='first' and a.verdict not in ('SKIP') order by a.id",
        p.id,
        build["id"],
    ):
        if a["case_id"] not in p.cases:
            continue
        last[a["case_id"]] = {"case": a["case_id"], "verdict": a["verdict"], "run": run_name(a["run"])}
    return {
        "build": build["id"],
        "planted": bool(build["fault"]),
        "last": list(last.values()),
        "untested": [c.id for c in p.cases.values() if c.group != "ai" and not c.skip and c.id not in last],
    }


class Desk:
    """One build at a time, in a thread: Unity takes minutes."""

    def __init__(self, store, runner):
        self.store, self.runner, self.building = store, runner, None

    def build(self, project: str, name: str, note: str):
        if self.building and not self.building["done"]:
            raise BadProfile("Đang có một bản build khác")
        if self.store.one("select id from runs where status in ('STARTING','RUNNING','RECOVERING')"):
            raise BadProfile("Đang có phiên chạy. Chờ phiên xong rồi hãy build.")
        self.building = {"project": project, "step": "Chuẩn bị", "done": False, "error": "", "build": "", "at": now()}
        threading.Thread(target=self._build, args=(project, name, note), daemon=True).start()
        return self.building

    def _build(self, project, name, note):
        b = self.building
        try:
            b["build"] = games.build(self.store, project, name, note=note, say=lambda t: b.update(step=t))
        except Exception as e:  # shown where the person is waiting for it
            b["error"] = str(e)[:500]
        b["done"] = True


def names_of(store, p) -> dict:
    """The facts this game has been seen to report, with their last values. Assertions may only use these."""
    known = {}
    row = store.one("select data from knowledge where project=?", p.id)
    if row:
        known |= json.loads(row["data"]).get("facts") or {}
    for r in reversed(
        store.all(
            "select a.data from attempts a join runs r on r.id=a.run where r.project=? and a.data like '%\"facts\"%' order by a.id desc limit 6",
            p.id,
        )
    ):
        known |= json.loads(r["data"]).get("facts") or {}
    return {k: v for k, v in known.items() if v is not None}


def approve(store, draft: dict, changes: dict) -> str:
    """Puts a draft into the profile. From here on its rule is binding, because a person said so."""
    p = profiles.load(draft["project"])
    data = {**json.loads(draft["data"]), **{k: v for k, v in changes.items() if v is not None}}
    n = 1
    while f"A{n:02d}" in p.cases or f"A-R{n:02d}" in p.rules:
        n += 1
    case_id, rule_id = f"A{n:02d}", f"A-R{n:02d}"
    case, rule = case_from(data, case_id, rule_id)
    dump = lambda x: yaml.safe_dump(x, allow_unicode=True, sort_keys=False, width=160)
    rules, file, meta = p.folder / "rules.yaml", p.folder / "cases" / f"{case_id}.yaml", p.folder / "profile.yaml"
    before, before_meta = rules.read_text("utf-8"), meta.read_text("utf-8")
    try:
        rules.write_text(re.sub(r"(?m)^\{\}\s*$", "", before).rstrip() + "\n" + dump({rule_id: rule}), "utf-8")
        file.parent.mkdir(exist_ok=True)
        file.write_text(dump(case), "utf-8")
        meta.write_text(
            re.sub(r"(?m)^profile_rev: (\d+)", lambda m: f"profile_rev: {int(m[1]) + 1}", before_meta, count=1), "utf-8"
        )
        profiles.load(draft["project"])
    except Exception as e:  # a profile that does not load would stop every other case too
        rules.write_text(before, "utf-8")
        meta.write_text(before_meta, "utf-8")
        file.unlink(missing_ok=True)
        raise BadProfile(f"Ca này chưa dùng được: {e}")
    store.update("drafts", draft["id"], status="approved", case_id=case_id, data=data)
    return case_id


def mount(app: FastAPI, store, runner):
    desk = app.state.desk = Desk(store, runner)

    def model():
        try:
            return ai.load("local")
        except ValueError:
            return None

    def mind(p):
        m = runner.mind(p)
        if m.provider is None:
            raise BadProfile("AI chưa nối. Mở trang AI và nhập địa chỉ máy chủ.")
        return m

    async def told(work):
        """What went wrong with the AI, in words, instead of a 500."""
        try:
            return await work
        except (BadProfile, KeyError, asyncio.CancelledError):
            raise
        except Exception as e:
            raise BadProfile(f"AI chưa trả lời được: {e}")

    # ---------------------------------------------------------------- the model

    @app.get("/api/ai")
    def status():
        m = model()
        rows = store.all("select task, ms, prompt, completion, ok from ai_calls order by id desc limit 2000")
        tasks = {}
        for r in rows:
            tasks.setdefault(r["task"], []).append(r)

        def about(task, calls):
            good = sorted(c["ms"] for c in calls if c["ok"])
            return {
                "task": task,
                "title": TASKS.get(task, task),
                "calls": len(calls),
                "ok": sum(c["ok"] for c in calls),
                "ms": good[len(good) // 2] if good else None,
                "p90": good[int(len(good) * 0.9)] if good else None,
                "tokens": sum(c["prompt"] + c["completion"] for c in calls),
            }

        played = store.all(
            "select a.data, a.case_id, a.run, r.project from attempts a join runs r on r.id=a.run where a.kind='first' and a.data like '%\"played\": [{%' order by a.id desc limit 300"
        )
        goals = [
            {**g, "project": r["project"], "run": run_name(r["run"])}
            for r in played
            if (d := json.loads(r["data"]).get("ai") or {}).get("model") != ai.Dice.name
            for g in d.get("played", [])
            if g["until"]
        ]  # blind presses are the yardstick, not the AI
        by_goal = {}
        for g in goals:  # newest first
            by_goal.setdefault((g["project"], g["goal"]), []).append({k: g[k] for k in ("run", "reached", "moves")})
        tries = [{"project": k[0], "goal": k[1], "tries": v[:12][::-1]} for k, v in by_goal.items()][:8]
        drafts = {r["status"]: r["c"] for r in store.all("select status, count(*) c from drafts group by status")}
        return {
            **(m.status() if m else {"state": "missing", "models": []}),
            "thinking": runner.thinking,
            "tasks": [about(t, c) for t, c in sorted(tasks.items(), key=lambda x: -len(x[1]))],
            "goals": {"tried": len(goals), "reached": sum(g["reached"] for g in goals), "each": tries},
            "drafts": drafts,
            "lessons": store.one("select count(*) c from lessons where dropped=0")["c"],
            "recent": store.all("select at, task, ms, completion, ok, why from ai_calls order by id desc limit 12"),
        }

    @app.post("/api/ai/connect")
    async def connect(body: Connect):
        m = model()
        if m is None:
            raise BadProfile("Không có phần nối AI trong brain/providers")
        try:
            return await m.connect(body.url, body.key, body.model, body.slots, body.outside)
        except ValueError as e:
            raise BadProfile(str(e))

    # ---------------------------------------------------------------- asking and learning

    @app.post("/api/ask")
    async def ask(body: Ask):
        p = profiles.load(body.project_id)
        build = store.one(
            "select * from builds where project=? and (? is null or id=?) order by created desc limit 1",
            p.id,
            body.build_id,
            body.build_id,
        )
        source = Path((p.data.get("source") or {}).get("path") or "/nonexistent")
        changed = (
            await asyncio.to_thread(profiles.changed_files, source, build["commit_id"])
            if build and source.is_dir()
            else []
        )
        answer = await told(mind(p).plan(p, body.wish, names_of(store, p), changed, recent_lines(store, p.id)))
        named = (
            [
                b
                for b in store.all("select id, fault from builds where project=? order by created desc", p.id)
                if re.search(rf"(?<![\w-]){re.escape(b['id'])}(?![\w-])", f"{answer['say']} {body.wish}")
            ]
            if answer["kind"] == "answer"
            else []
        )
        answer["seen"] = [tested(store, p, b) for b in named[:3]]
        return {
            **answer,
            "project": p.id,
            "build": build["id"] if build else None,
            "titles": {c: p.cases[c].title for c in answer["cases"]},
        }

    @app.post("/api/write")
    async def write(body: Write):
        p = profiles.load(body.project_id)
        names = names_of(store, p)
        if not names:
            raise BadProfile("AI chưa biết game này. Cho AI làm quen với game trước.")
        return {"drafts": await told(mind(p).write_cases(p, body.wish, body.material, names))}

    drawing = set()

    @app.get("/api/journey")
    def way(project: str):
        return {**journey.about(store, profiles.load(project).id), "drawing": project in drawing}

    @app.post("/api/journey")
    async def draw(body: Draw):
        p = profiles.load(body.project_id)
        if p.id in drawing:
            raise BadProfile("AI đang lập bản đồ game này rồi")
        drawing.add(p.id)
        try:
            await told(journey.draw(store, mind(p), p))
        finally:
            drawing.discard(p.id)
        return way(p.id)

    @app.post("/api/journey/{id_}/again")
    def once_more(id_: int):
        """The person wants this stretch and those after it played again."""
        s = store.one("select project, n from stretches where id=?", id_)
        if s is None:
            raise KeyError(str(id_))
        store.do("update stretches set status='new', times=0, note='' where project=? and n>=?", s["project"], s["n"])
        return way(s["project"])

    @app.get("/api/knowledge")
    def knowledge(project: str):
        p = profiles.load(project)
        row = store.one("select data, at from knowledge where project=?", p.id)
        known = {**json.loads(row["data"]), "at": row["at"]} if row else None
        return {
            "known": known,
            "lessons": store.all(
                "select id, text, seen, at from lessons where project=? and dropped=0 order by seen desc, id desc", p.id
            ),
            "drafts": [
                {**d, "data": json.loads(d["data"])}
                for d in store.all("select * from drafts where project=? and status='new' order by id desc", p.id)
            ],
        }

    @app.post("/api/lessons/{id_}/drop")
    def drop(id_: int):
        store.update("lessons", id_, dropped=1)
        return {"ok": True}

    def draft(id_):
        d = store.one("select * from drafts where id=?", id_)
        if d is None:
            raise KeyError(f"đề xuất {id_}")
        if d["status"] != "new":
            raise BadProfile("Đề xuất này đã xử lý rồi")
        return d

    @app.post("/api/drafts/{id_}/approve")
    def take(id_: int, body: Approve):
        return {"case_id": approve(store, draft(id_), body.model_dump())}

    @app.post("/api/drafts/{id_}/reject")
    def refuse(id_: int):
        store.update("drafts", draft(id_)["id"], status="rejected")
        return {"ok": True}

    @app.post("/api/runs/{name}/keep")
    def keep(name: str):
        """The way the AI found becomes a fixed case that no longer needs it: same presses, same pauses."""
        number = run_number(name)
        run = store.run(number)
        a = store.one(
            "select data from attempts where run=? and case_id='AI-GOAL' and verdict='PASS' order by id desc limit 1",
            number,
        )
        path = ((json.loads(a["data"]).get("ai") or {}).get("path") or []) if a else []
        until = run["goal"].get("until")
        if not path or not until:
            raise BadProfile("Phiên này không có đường chơi đã được xác nhận")
        goal = run["goal"]["goal"]
        steps = [*path, {"wait": {"when": until, "timeout": 30}}, {"shot": "end"}]
        data = {
            "title": goal[:90],
            "why": f"Đường AI tìm được ở {run_name(number)}, đi lại không cần AI.",
            "severity": "P1",
            "goal": goal,
            "reached_when": until,
            "rule": f"Đi theo các bước này thì tới được: {goal}"[:220],
            "broken": f"Không còn tới được: {goal}"[:160],
            "expect": until,
            "path": True,
            "steps": steps,
        }
        return {
            "draft": store.insert(
                "drafts",
                project=run["project"],
                kind="case",
                data=data,
                source=f"Đường chơi của {run_name(number)}",
                at=now(),
            )
        }

    @app.post("/api/issues/{id_}/explain")
    async def explain(id_: str):
        return await told(runner.explain(id_))

    # ---------------------------------------------------------------- bringing a game in

    @app.get("/api/games/inspect")
    def inspect(path: str):
        return {**games.inspect(path), "taken": profiles.names()}

    @app.post("/api/games")
    def add(body: Game):
        games.add(body.id, body.path, body.title, body.drop)
        return {"id": body.id}

    @app.get("/api/bundles/inspect")
    def look_at(path: str):
        return games.look_at(path)

    @app.get("/api/bundles/nearby")
    def nearby():
        return bundle.nearby()

    @app.post("/api/bundles/choose")
    async def choose():
        """The Mac's own file chooser: a web page may not learn where a dropped file lies."""
        p = await asyncio.create_subprocess_exec(
            "osascript",
            "-e",
            "tell me to activate",
            "-e",
            'POSIX path of (choose file with prompt "Chọn file .apk hoặc .ipa" of type {"apk", "ipa", "xcarchive", "com.apple.application-bundle", "com.apple.xcode.archive"})',
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            out, _ = await asyncio.wait_for(p.communicate(), 300)
        except asyncio.TimeoutError:
            p.kill()
            return {"path": ""}
        return {"path": out.decode().strip().rstrip("/")}

    @app.post("/api/bundles")
    def add_bundle(body: Bundle):
        return games.add_bundle(store, body.path, body.project)

    @app.post("/api/games/{project}/build")
    async def build(project: str, body: Build):
        profiles.load(project)
        return desk.build(project, body.name, body.note)

    @app.get("/api/building")
    def building():
        return desk.building or {"done": True, "build": "", "error": "", "step": "", "project": ""}
