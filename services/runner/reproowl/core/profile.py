"""A game's profile: what it can do, its cases and the rules they are judged by. Everything is checked before a job starts."""

import fnmatch
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from reproowl import paths
from reproowl.core import facts

STEPS = {
    "wait",
    "tap",
    "hold",
    "key",
    "drag",
    "walk_to",
    "look_at",
    "check",
    "compare",
    "remember",
    "shot",
    "relaunch",
    "explore",
    "pause",
    "play",
    "look",
    "auto",
    "recheck",
    "watch",
}


class BadProfile(ValueError):
    pass


@dataclass
class Case:
    id: str
    title: str
    steps: list
    why: str = ""
    skip: str = ""
    replaces: str = ""
    controls: list = field(default_factory=list)
    needs: list = field(default_factory=lambda: ["observe", "input", "reset"])
    touches: list = field(default_factory=list)
    smoke: bool = False
    frame_watch: bool = False
    group: str = "main"
    severity: str = "P1"
    skill: str = ""
    device: str = ""


@dataclass
class Profile:
    id: str
    rev: int
    data: dict
    rules: dict
    cases: dict
    folder: Path

    @property
    def limits(self):
        limits = {"wall_minutes": 20, "workers": 1, "reproduce_attempts": 3, "recoveries": 1, "case_minutes": 5}
        limits.update(self.data.get("limits") or {})
        return limits

    def sharing(self) -> dict:
        m = self.data.get("mcp") or {}
        # YAML reads a bare `off` as False
        report = m.get("report_sharing") or "off"
        return {
            "report": report if report in ("off", "summary", "full") else "off",
            "media": m.get("share_media") is True,
        }


def built_in() -> dict[str, Case]:
    """What the AI can do in any game before anyone has written a case for it."""
    return {
        "AI-LEARN": Case(
            "AI-LEARN",
            "AI làm quen với game",
            [
                {
                    "play": {
                        "learn": True,
                        "goal": "Get to know this game: open every screen you can, start playing, try to win.",
                        "seconds": 240,
                    }
                },
                {"look": {}},
            ],
            group="ai",
            skill="ai.learn",
            why="Tự chơi thử, ghi lại cách chơi và đề xuất ca kiểm tra.",
        ),
        "AI-TEST": Case(
            "AI-TEST",
            "AI tự test",
            [{"auto": {}}],
            group="ai",
            needs=["observe", "input"],
            skill="ai.test",
            why="AI tự chọn điều đáng thử, chơi, soi UI trên nhiều máy, đo hiệu năng và báo kết quả.",
        ),
        "AI-RECHECK": Case(
            "AI-RECHECK",
            "Test lại một lỗi",
            [],
            group="ai",
            needs=["observe", "input"],
            skill="ai.test",
            why="Đi lại đường cũ và xem đúng lỗi đó còn không.",
        ),
        "AI-WATCH": Case(
            "AI-WATCH",
            "Bạn chơi, ReproOwl quan sát",
            [],
            group="ai",
            needs=["observe", "input"],
            skill="watch",
            why="Đo giao diện, tốc độ, Console và số liệu trong lúc bạn chơi, ghi lại đường đi tới từng lỗi.",
        ),
        "MODEL-SCAN": Case(
            "MODEL-SCAN",
            "Quét model 3D",
            [],
            group="ai",
            needs=[],
            skill="model.scan",
            why="Tìm model, prefab và tham chiếu bị thiếu, hỏng hoặc quá nặng.",
        ),
        "AI-GOAL": Case(
            "AI-GOAL",
            "AI làm theo yêu cầu",
            [],
            group="ai",
            skill="ai.play",
            why="Bạn nói điều cần thử, AI tự tìm cách chơi tới đó.",
        ),
    }


def _lines(step: dict):
    kind, body = next(iter(step.items()))
    if isinstance(body, dict):
        for key in ("when", "until", "expect"):
            yield from body.get(key) or []


def load(project: str) -> Profile:
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", project):
        raise BadProfile("bad project id")
    folder = paths.games() / project
    file = folder / "profile.yaml"
    if not file.exists():
        raise BadProfile(f"no profile for project {project}")
    data = yaml.safe_load(file.read_text("utf-8"))
    rules = yaml.safe_load((folder / "rules.yaml").read_text("utf-8")) or {}
    cases = {}
    for path in sorted((folder / "cases").glob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        case = Case(**raw)
        if case.id in cases:
            raise BadProfile(f"{case.id} is defined twice")
        for n, step in enumerate(case.steps, 1):
            if not isinstance(step, dict) or len(step) != 1 or next(iter(step)) not in STEPS:
                raise BadProfile(f"{case.id} step {n}: unknown step {step}")
            for line in _lines(step):
                facts.parse(line)
            kind, body = next(iter(step.items()))
            if kind in ("check", "compare") and body.get("rule") not in rules:
                raise BadProfile(f"{case.id} step {n}: rule {body.get('rule')} is not defined")
        cases[case.id] = case
    cases |= {k: v for k, v in built_in().items() if k not in cases}
    for name in data.get("suite") or []:
        if name not in cases:
            raise BadProfile(f"suite names {name}, which does not exist")
    return Profile(data["project_id"], data["profile_rev"], data, rules, cases, folder)


def skills() -> list[dict]:
    return [yaml.safe_load(f.read_text("utf-8")) for f in sorted((paths.ROOT / "skills").glob("*.yaml"))]


def names() -> list[str]:
    return sorted(p.parent.name for p in paths.games().glob("*/profile.yaml"))


def changed_files(source: Path, since: str | None) -> list[str]:
    git = lambda *a: (
        subprocess.run(
            ["git", "--no-optional-locks", "-C", str(source), *a], capture_output=True, text=True, timeout=30
        ).stdout
    )
    files = {line[3:].strip('"') for line in git("status", "--porcelain").splitlines()}
    if since and re.fullmatch(r"[0-9a-f]{7,40}", since):
        files |= set(git("diff", "--name-only", since, "HEAD").splitlines())
    return sorted(files)


def state_of(source: Path) -> tuple[str, int]:
    """(commit, files changed since) of a project folder; empty when it is no repository."""
    git = lambda *a: (
        subprocess.run(
            ["git", "--no-optional-locks", "-C", str(source), *a], capture_output=True, text=True, timeout=30
        ).stdout
    )
    return (
        (git("rev-parse", "HEAD").strip(), len(git("status", "--porcelain").splitlines()))
        if source.is_dir()
        else ("", 0)
    )


def choose(
    profile: Profile, mode: str, suite: list[str] | None, changed: list[str] | None = None
) -> list[tuple[str, str]]:
    """(case, why) in the order to run: controls come before the variants that are judged against them."""
    if suite:
        missing = [s for s in suite if s not in profile.cases]
        if missing:
            raise BadProfile(f"unknown case: {', '.join(missing)}")
        picked = {s: "được yêu cầu" for s in suite}
    elif mode == "recent":
        picked = {}
        for case in profile.cases.values():
            hit = next((f for f in changed or [] for g in case.touches if fnmatch.fnmatch(f, g)), None)
            if hit:
                picked[case.id] = f"đụng tới {hit}"
            elif case.smoke:
                picked[case.id] = "nhóm luôn chạy"
    elif mode == "chaos":
        picked = {c.id: "nhóm thử biến thể" for c in profile.cases.values() if c.group == "chaos"}
    elif mode == "full":
        picked = {c.id: "toàn bộ hồ sơ" for c in profile.cases.values() if c.group != "ai"}
    elif mode == "watch":
        picked = {"AI-WATCH": "bạn chơi"}
    elif mode in ("learn", "goal", "test", "recheck"):
        picked = {f"AI-{mode.upper()}": "AI tự chơi"}
    elif mode == "models":
        picked = {"MODEL-SCAN": "quét model"}
    else:
        picked = {c: "bộ mặc định" for c in profile.data.get("suite") or []}
    for name in list(picked):
        for control in profile.cases[name].controls:
            picked.setdefault(control, f"ca đối chứng của {name}")
    order = {c: i for i, c in enumerate(profile.cases)}
    needed = {c for name in picked for c in profile.cases[name].controls}
    return sorted(picked.items(), key=lambda p: (p[0] not in needed, order[p[0]]))
