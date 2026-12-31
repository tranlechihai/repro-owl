"""
From a problem to its end without anyone carrying it: Claude Code looks at it, changes the code or argues against it,
ReproOwl plays the same steps again, and what is still broken goes back. A person starts it for each problem, and is asked
when Claude disagrees or the rounds are used up.
"""

import asyncio
import json
import shutil
import time
from pathlib import Path

from reproowl import paths
from reproowl.core import findings
from reproowl.core import profile as profiles
from reproowl.core.profile import BadProfile
from reproowl.core.store import LIVE, Store, now, run_name
from reproowl.scheduler import auto, coder
from reproowl.scheduler.coder import CoderError
from reproowl.targets import editors
from reproowl.targets.editors import NotNow

ROUNDS = 3
LOOK, QUIET, SETTLE = 2, 180, 4  # seconds: between looks, another Claude Code session silent, Unity calm after new code
RELOAD = 60  # seconds that Unity may still call itself ready before it takes in new scripts
AWAY = 2  # times a retest may fail to get there before a person is asked
WORKING = ("waiting", "claude", "ready", "retest")  # it goes on by itself
ASKING = ("objected", "yours")  # a person has to say something
OBJECTIONS = {
    "not_a_bug": "Claude cho rằng đây không phải lỗi",
    "not_worth_it": "Claude cho rằng không đáng sửa",
    "needs_you": "Claude cần bạn",
}


class Loop:
    def __init__(self, store: Store, issue_of, again):
        self.store, self.issue_of, self.again = store, issue_of, again  # again(id, build) starts a retest
        self.tasks: dict[str, asyncio.Task] = {}
        self.calm: dict[str, float] = {}

    # ---------------------------------------------------------------- what a person or Claude says

    def start(self, id_: str, note: str = ""):
        i = self.issue_of(id_)
        self.folder(i["project"])
        coder.program()
        if (self.row(id_) or {}).get("stage") in WORKING:
            return
        shutil.rmtree(self.place(id_), ignore_errors=True)
        self.store.do("delete from loops where issue=?", id_)
        self.store.insert("loops", issue=id_, project=i["project"], stage="waiting", at=now(), data={"note": note})
        self.store.update("issues", id_, status="sent", decision="")
        findings.log(self.store, id_, "you", "Giao Claude sửa" + (f": {note}" if note else ""))

    def object(self, id_: str, kind: str, reason: str):
        """Claude disagrees, from here or from a conversation in VS Code."""
        if self.row(id_) is None:
            project = self.issue_of(id_)["project"]
            self.store.insert("loops", issue=id_, project=project, stage="objected", at=now(), data={})
        self.move(id_, "yours" if kind == "needs_you" else "objected", OBJECTIONS[kind], kind=kind, said=reason)
        findings.log(self.store, id_, "claude", f"{OBJECTIONS[kind]}: {reason}")

    def insist(self, id_: str, note: str = ""):
        """Heard, and it has to be fixed all the same."""
        row = self.must(id_)
        if row["stage"] in WORKING:
            raise BadProfile("Claude đang làm lỗi này rồi")
        word = "The developer read your answer and wants this fixed. " + (f"They say: {note}" if note else "")
        self.move(id_, "waiting", "", round=1, more=word, misses=0)
        self.store.update("issues", id_, status="sent", decision="")
        findings.log(self.store, id_, "you", "Vẫn sửa" + (f": {note}" if note else ""))

    def stop(self, id_: str):
        self.must(id_)
        if task := self.tasks.pop(id_, None):
            task.cancel()
        self.move(id_, "stopped", "Bạn đã dừng vòng sửa")
        self.store.update("issues", id_, status="open")
        findings.log(self.store, id_, "you", "Dừng vòng sửa")

    def undo(self, id_: str) -> list[str]:
        row = self.must(id_)
        if row["stage"] in ("claude", "retest"):
            raise BadProfile("Dừng vòng sửa trước rồi mới hoàn tác")
        try:
            files = coder.undo(self.folder(row["project"]), self.place(id_) / "before", row["data"].get("marks") or {})
        except CoderError as e:
            raise BadProfile(str(e))
        self.move(id_, "stopped", "Đã trả code về như trước khi Claude sửa", files=[], marks={}, diff="")
        self.store.update("issues", id_, status="open")
        findings.log(self.store, id_, "you", "Hoàn tác phần Claude đã sửa", files=files)
        return files

    def loaded(self, id_: str):
        """A person says that Unity has the new code, for a plugin that cannot be asked."""
        if self.must(id_)["stage"] == "ready":
            self.move(id_, "ready", "", loaded=True)

    def test_again(self, id_: str):
        """Claude's change stays as it is and is played once more, for example because the build was an old one."""
        row = self.must(id_)
        if row["stage"] != "yours":
            raise BadProfile("Chưa có gì mới để test lại")
        self.move(id_, "ready", "", loaded=False, clean=0, misses=0, fixed_at=self._since(row))
        self.store.update("issues", id_, status="fixed", decision="")
        findings.log(self.store, id_, "you", "Test lại phần Claude đã sửa")

    # ---------------------------------------------------------------- the record

    def row(self, id_: str) -> dict | None:
        row = self.store.one("select * from loops where issue=?", id_)
        return {**row, "data": json.loads(row["data"])} if row else None

    def must(self, id_: str) -> dict:
        if (row := self.row(id_)) is None:
            raise BadProfile("Lỗi này chưa giao cho Claude")
        return row

    def card(self, id_: str) -> dict | None:
        if (row := self.row(id_)) is None:
            return None
        d = row["data"]
        return {
            **{k: row[k] for k in ("stage", "round", "says", "session", "at")},
            "rounds": ROUNDS,
            "run": run_name(row["run"]) if row["run"] else None,
            "asking": row["stage"] in ASKING,
            "working": row["stage"] in WORKING,
            **{k: d.get(k) for k in ("kind", "said", "cause", "files", "diff")},
        }

    def move(self, id_: str, stage: str, says: str, round=None, run=None, **data):
        row = self.must(id_)
        self.store.do(
            "update loops set stage=?, says=?, round=?, run=coalesce(?, run), at=?, data=? where issue=?",
            stage,
            says,
            round or row["round"],
            run,
            now() if stage != row["stage"] else row["at"],
            json.dumps({**row["data"], **data}, ensure_ascii=False),
            id_,
        )

    def wait(self, row: dict, why: str):
        if row["says"] != why:
            self.move(row["issue"], row["stage"], why)

    def folder(self, project: str) -> Path:
        folder = Path((profiles.load(project).data.get("source") or {}).get("path") or "/nonexistent")
        if not folder.is_dir():
            raise BadProfile("Chưa biết thư mục code của game này. Chọn thư mục rồi giao lại.")
        return folder

    def place(self, id_: str) -> Path:
        return paths.home() / "loop" / id_

    # ---------------------------------------------------------------- going on by itself

    async def watch(self):
        # what Claude was doing when the service ended is asked again, in the same conversation
        self.store.do("update loops set stage='waiting' where stage='claude'")
        try:
            while True:
                await self.look()
                await asyncio.sleep(LOOK)
        finally:
            for t in self.tasks.values():
                t.cancel()
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    async def look(self):
        for r in self.store.all("select issue from loops where stage='yours'"):
            self._newer(self.row(r["issue"]))
        for r in self.store.all(f"select issue from loops where stage in {WORKING} order by rowid"):
            row = self.row(r["issue"])
            try:
                await getattr(self, "_" + row["stage"])(row)
            except (BadProfile, NotNow, CoderError) as e:
                self.wait(row, str(e))
            except Exception as e:  # one broken problem must not hold up the others
                self.ask(row, f"Vòng sửa bị lỗi: {type(e).__name__}: {e}"[:300])

    def _newer(self, row):
        """A build that came after the one that failed answers by itself what a person was asked."""
        if row["project"] not in editors.Editor.open and self._build(row["project"], self._since(row)):
            self.test_again(row["issue"])

    def _since(self, row) -> str:
        """Builds after this have not been tried yet."""
        tested = self.store.one("select created from builds where id=?", row["data"].get("build") or "")
        return tested["created"] if tested else row["at"]

    def _build(self, project: str, after: str) -> dict | None:
        return self.store.one(
            "select id from builds where project=? and created>? and command not like ? order by created desc limit 1",
            project,
            after,
            f'["{editors.COMMAND}%',
        )

    def ask(self, row: dict, why: str):
        self.move(row["issue"], "yours", why, kind=None)
        self.store.update("issues", row["issue"], status="open")
        findings.log(self.store, row["issue"], "owl", why)

    def _playing(self, project: str) -> bool:
        return bool(self.store.one(f"select id from runs where project=? and status in {LIVE}", project))

    async def _waiting(self, row):
        """One at a time in each project, and never while something plays the code that is about to change."""
        id_, project = row["issue"], row["project"]
        inside = project in editors.Editor.open
        others = self.store.all("select issue, stage from loops where project=? and issue<>?", project, id_)
        if any(o["stage"] == "claude" or inside and o["stage"] in ("ready", "retest") for o in others):
            return self.wait(row, "Chờ Claude làm xong lỗi trước")
        if inside and self._playing(project):
            return self.wait(row, "Chờ lượt test đang chạy")
        folder = self.folder(project)
        ours = [r["session"] for r in self.store.all("select session from loops")]
        if await asyncio.to_thread(auto.coder, folder, None, ours) < QUIET:
            return self.wait(row, "Chờ phiên Claude khác trong project này làm xong")
        self.move(id_, "claude", "")
        self.tasks[id_] = asyncio.create_task(self._work(self.must(id_), folder))

    async def _claude(self, row):
        if (task := self.tasks.get(row["issue"])) is None or task.done():
            self.tasks.pop(row["issue"], None)
            if self.must(row["issue"])["stage"] == "claude":
                self.ask(row, "Claude dừng giữa chừng")

    async def _work(self, row, folder: Path):
        id_, place = row["issue"], self.place(row["issue"])
        try:
            text = await asyncio.to_thread(self._letter, row)
            got = await coder.work(folder, text, row["session"], place / "pictures", place / "before")
        except asyncio.CancelledError:
            raise
        except CoderError as e:
            return self.ask(row, str(e))
        except Exception as e:
            return self.ask(row, f"Không chạy được Claude Code: {type(e).__name__}: {e}"[:300])
        self.store.do("update loops set session=? where issue=?", got["session"], id_)
        files = coder.changed(folder, place / "before")
        about = {
            "cause": got["cause"],
            "said": got["says"],
            "files": files,
            "marks": coder.marks(folder, files),
            "diff": coder.difference(folder, place / "before", files),
            "more": "",
        }
        if got["outcome"] != "fixed":
            self.move(id_, "claude", "", **about)
            return self.object(id_, got["outcome"], got["says"])
        if about["marks"] == row["data"].get("marks", {}):
            self.move(id_, "claude", "", **about)
            return self.ask(row, f"Claude nói đã sửa nhưng không đổi file nào: {got['says']}")
        self.move(id_, "ready", "", **about, fixed_at=now(), loaded=False, asked=False, clean=0, misses=0)
        self.store.update("issues", id_, status="fixed")
        findings.log(self.store, id_, "claude", got["says"], files=files)

    def _letter(self, row) -> str:
        """The first round tells all. Later ones only what is new, because the conversation goes on."""
        i, d = self.issue_of(row["issue"]), row["data"]
        shots = self._pictures(row, i)
        seen = "\n\nPictures:\n" + "\n".join(map(str, shots)) if shots else ""
        if row["session"]:
            return (d.get("more") or "You were interrupted. Go on with this problem, and give your answer.") + seen
        said = [f"- {l['what']}" for l in i["log"] if l["who"] in ("you", "claude")][-8:]
        guess = (i["ai"] or {}).get("summary")
        parts = [
            findings.brief(i),
            f"What should be: {'; '.join(map(str, i['expected'].values()))}" if i["expected"] else "",
            f"A small model guessed this cause, it may be wrong: {guess}" if guess else "",
            "Said about it before:\n" + "\n".join(said) if said else "",
            f"The developer adds: {d['note']}" if d.get("note") else "",
            d.get("more") or "",
        ]
        return "\n\n".join(p for p in parts if p) + seen

    def _pictures(self, row, i) -> list[Path]:
        """Copies, so that Claude Code needs no way into the evidence itself."""
        root, to, spot = paths.evidence(), self.place(row["issue"]) / "pictures", i["spot"]
        if run := row["data"].get("failed_run"):
            found = self.store.all(
                "select path from artifacts where run=? and kind='image' order by attempt desc, id desc limit 3", run
            )
            files = [root / f["path"] for f in found][::-1]
        else:
            folder = root / (spot.get("folder") or "")
            names = [spot.get("shot"), *(spot.get("frames") or [])[:3], *(spot.get("views") or [])[:4]]
            files = [folder / n for n in dict.fromkeys(filter(None, names)) if isinstance(n, str)]
        to.mkdir(parents=True, exist_ok=True)
        copies = []
        for n, f in enumerate(f for f in files if f.is_file()):
            copies.append(Path(shutil.copyfile(f, to / f"{row['round']}-{n + 1}{f.suffix}")))
        return copies

    async def _ready(self, row):
        """The new code has to be in the game before it is played: loaded by Unity, or in a newer build."""
        id_, project, d = row["issue"], row["project"], row["data"]
        editor = editors.Editor.open.get(project)
        if editor is None:
            if (build := self._build(project, d["fixed_at"])) is None:
                return self.wait(row, "Đã sửa. Thêm bản build mới, hoặc mở game trong Unity, để test lại")
            return self._retry(row, build["id"])
        if editor.state != "ready" or editor.mine or self._playing(project):
            self.calm.pop(id_, None)
            return self.wait(row, "Đã sửa. Chờ Unity rảnh để test lại")
        if not d.get("loaded"):
            if "refresh" not in editor.can:
                return self.wait(row, "Đã sửa. Bấm sang cửa sổ Unity cho nó nạp code mới, rồi bấm Test lại ngay")
            self.move(id_, "ready", "Unity đang nạp code mới", loaded=True, asked_at=time.time())
            self.calm.pop(id_, None)
            try:
                await editor.ask("refresh", 60)
            except NotNow:
                if editors.Editor.open.get(project) is editor:  # refused; a line that was cut means it is loading
                    self.move(id_, "ready", "Đã sửa. Chờ Unity rảnh để test lại", loaded=False)
            return
        scripts = any(f.endswith(".cs") for f in d["files"])
        if (
            scripts
            and not editor.errors
            and editor.since < d.get("asked_at", 0)
            and time.time() - d["asked_at"] < RELOAD
        ):
            return  # new scripts always break the line for a moment: until then it is the old game that would be played
        clock = asyncio.get_running_loop().time()
        if clock - self.calm.setdefault(id_, clock) < SETTLE:
            return
        if editor.errors:
            if not any(Path(f).name in editor.errors for f in d["files"]):
                return self.wait(row, "Đã sửa. Chờ hết lỗi biên dịch ở file khác")
            return self._back(
                row,
                f"The code does not compile after your change:\n{editor.errors[:3000]}",
                "Code Claude sửa không biên dịch được",
            )
        self.calm.pop(id_, None)
        self._retry(row, None)

    def _retry(self, row, build):
        run = self.again(row["issue"], build)["run_id"]
        self.move(row["issue"], "retest", "", run=int(run[1:]), build=build)

    async def _retest(self, row):
        id_, number, d = row["issue"], row["run"], row["data"]
        run = self.store.one("select status, reason from runs where id=?", number)
        if run["status"] in LIVE:
            return
        found = self.store.one("select outcome from retests where run=? and issue=?", number, id_)
        outcome = found["outcome"] if found else "not_tested"
        if outcome == "not_seen":
            return self._gone(row)
        if outcome in ("still_there", "control_broken"):
            seen = self.store.one(
                "select c.observed from checks c join attempts a on a.id=c.attempt where a.run=? and c.verdict='FAIL' order by c.id desc limit 1",
                number,
            )
            what = "; ".join(map(str, json.loads(seen["observed"]).values())) if seen else ""
            told = (
                "The tester played the same steps again and the problem is still there."
                if outcome == "still_there"
                else "This problem is gone, but another case that passed before is now broken."
            )
            told += f" Seen this time: {what}" if what else ""
            return self._back(row, told + "\nLook again. Take back a change that did not help.", "Test lại vẫn còn lỗi")
        if run["status"] == "CANCELLED":
            return self.ask(row, "Lượt test lại đã bị dừng")
        misses = d.get("misses", 0) + 1
        if misses >= AWAY:
            why = f" ({run['reason']})" if run["reason"] else ""
            return self.ask(row, f"Đã sửa, nhưng test lại {misses} lần không tới được chỗ đó{why}")
        self.move(id_, "ready", "", misses=misses)

    def _gone(self, row):
        """A problem that only came now and then is not gone after one good try."""
        d, repro = row["data"], self.issue_of(row["issue"])["repro"] or {}
        clean, need = d.get("clean", 0) + 1, 3 if 0 < repro.get("hits", 0) < repro.get("tried", 0) else 1
        if clean < need:
            self.move(row["issue"], "ready", "", clean=clean)
            self.store.update("issues", row["issue"], status="fixed")
            return
        self.move(row["issue"], "gone", "", clean=clean)

    def _back(self, row, told: str, why: str):
        if row["round"] >= ROUNDS:
            return self.ask(row, f"{why} sau {ROUNDS} vòng. Bạn xem giúp")
        findings.log(self.store, row["issue"], "owl", f"{why}, giao lại Claude (vòng {row['round'] + 1}/{ROUNDS})")
        failed = row["run"] if row["stage"] == "retest" else None
        self.move(row["issue"], "waiting", "", round=row["round"] + 1, more=told, failed_run=failed)
        self.store.update("issues", row["issue"], status="sent")
