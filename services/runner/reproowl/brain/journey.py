"""
The whole game as stretches of play, first to last: what there is to do, how to get through, what must be right there, and how far testing has come.
Drawn by the AI from the game's own documents, scenes and script names, which are only ever read. A long game is played over many runs,
each going on from the save of the one before.
"""

import re
from pathlib import Path

from reproowl.core.store import Store, now, run_name

SKIP = {
    "library",
    "temp",
    "logs",
    "obj",
    "build",
    "builds",
    "packages",
    "node_modules",
    "evidence",
    "sourceart",
    "plugins",
    "usersettings",
    "art",
    "audio",
    "voice",
    "tools",
    "thirdparty",
    "textmesh pro",
}
TELLS = {
    "luong": 5,
    "nhiem-vu": 5,
    "nhiemvu": 5,
    "huong-dan": 4,
    "giai": 4,
    "kich-ban": 4,
    "man-choi": 5,
    "cot-truyen": 2,
    "flow": 5,
    "mission": 5,
    "quest": 5,
    "level": 5,
    "walkthrough": 6,
    "gdd": 5,
    "design": 4,
    "campaign": 4,
    "gameplay": 5,
    "guide": 3,
    "script": 2,
    "story": 2,
    "readme": 1,
}
NOT = (
    "contributing",
    "changelog",
    "license",
    "todo",
    "viec-tiep-theo",
    "status",
    "verification",
    "report",
    "style",
    "build",
    "notes",
)
MOST, PIECE = 48000, 9000  # characters of documents read, and in one question
TRIES = 3  # times a stretch is tried before the journey goes on without it
OPEN, DONE = ("new", "missed"), ("held", "reached")


def plain(text: str) -> str:
    from reproowl.play.gaze import plain as p

    return p(text)


def material(source: Path) -> dict:
    """What the game's folder says about the way through it."""
    docs = []
    for f in [f for e in ("*.md", "*.txt") for f in source.rglob(e)] if source.is_dir() else []:
        inside = f.relative_to(source).parts
        if (
            len(inside) > 5
            or any(p.lower() in SKIP or p.startswith((".", "~")) for p in inside[:-1])
            or f.stat().st_size > 400_000
        ):
            continue
        name = plain(f.stem)
        worth = sum(v for k, v in TELLS.items() if k in name) - 4 * any(n in name for n in NOT)
        if worth > 0:
            docs.append((worth, f))
    texts, left = [], MOST
    for _, f in sorted(docs, key=lambda d: (-d[0], str(d[1]))):
        text = f.read_text("utf-8", "replace").strip()[:left]
        if len(text) > 200:
            texts.append({"name": str(f.relative_to(source)), "text": text})
            left -= len(text)
        if left < 1000:
            break
    scripts = []
    if (source / "Assets").is_dir() and not texts:  # names say little, so only when nothing says more
        scripts = sorted(
            {
                f.stem
                for f in (source / "Assets").rglob("*.cs")
                if not {p.lower() for p in f.relative_to(source).parts[:-1]} & (SKIP | {"editor", "tests"})
            }
        )[:150]
    return {"docs": texts, "scenes": scenes(source), "scripts": scripts}


def scenes(source: Path) -> list[str]:
    """What the game is built from, in order. Empty when the project is not here."""
    settings = source / "ProjectSettings/EditorBuildSettings.asset"
    return (
        [
            Path(m[1]).stem
            for m in re.finditer(r"enabled: 1\s+path: (.+\.unity)", settings.read_text("utf-8", "replace"))
        ]
        if settings.is_file()
        else []
    )


def pieces(text: str) -> list[str]:
    """Cut before headings, so one task is not told in two halves."""
    out = [""]
    for part in re.split(r"(?m)^(?=#{1,4} )", text):
        if len(out[-1]) + len(part) > PIECE and out[-1]:
            out.append("")
        out[-1] += part
    return [x[k : k + PIECE] for x in out for k in range(0, len(x), PIECE) if x[k : k + PIECE].strip()]


async def draw(store: Store, mind, p) -> int:
    """Asks the AI for the whole way and keeps it. What was already reached under the same title stays reached."""
    m = material(Path((p.data.get("source") or {}).get("path") or "/nonexistent"))
    found = await mind.stretches(
        p, [(d["name"], x) for d in m["docs"] for x in pieces(d["text"])], m["scenes"], m["scripts"]
    )
    if not found:
        raise ValueError("AI chưa rút ra được chặng nào. Game cần có tài liệu, hoặc cho AI làm quen một lượt trước.")
    before = {plain(r["title"]): r for r in store.all("select * from stretches where project=?", p.id)}
    with store.lock:
        store.do("delete from stretches where project=?", p.id)
        for n, s in enumerate(found, 1):
            old = before.get(plain(s["title"])) or {}
            store.insert(
                "stretches",
                project=p.id,
                n=n,
                chapter=s["chapter"],
                title=s["title"],
                goal=s["goal"],
                done=s["done"],
                right=s["right"],
                source=s["source"],
                status=old.get("status", "new"),
                times=old.get("times", 0),
                run=old.get("run"),
                note=old.get("note", ""),
                at=now(),
            )
    return len(found)


def about(store: Store, project: str) -> dict:
    rows = store.all("select * from stretches where project=? order by n", project)
    ahead = {s["id"]: s["why"] for s in ahead_of(rows)[:3]}
    return {
        "stretches": [
            {**r, "run": run_name(r["run"]) if r["run"] else None, "next": ahead.get(r["id"], "")} for r in rows
        ],
        "reached": sum(r["status"] in DONE or r["status"] == "broken" for r in rows),
        "all": len(rows),
    }


def ahead_of(rows: list[dict]) -> list[dict]:
    """A game is played from front to back: the first stretch nobody got through, then those after it."""
    out = []
    for r in rows:
        if r["status"] == "new" or r["status"] == "missed" and r["times"] < TRIES:
            why = "chặng kế tiếp chưa ai đi" if not r["times"] else f"đã thử {r['times']} lần, chưa qua được"
            out.append({**r, "why": why})
    return out


def missions(store: Store, project: str, most=12) -> list[dict]:
    rows = ahead_of(store.all("select * from stretches where project=? order by n", project))
    return [
        {
            "goal": f"{s['title']}. {s['goal']}" + (f" Xong khi: {s['done']}" if s["done"] else ""),
            "until": [],
            "right": s["right"],
            "why": s["why"][0].upper() + s["why"][1:],
            "stretch": s["id"],
            "title": s["title"],
            "card": "",
        }
        for s in rows[:most]
    ]


def came(store: Store, id_: int, run: int | None, there: bool, verdict: str, note=""):
    status = "missed" if not there else verdict if verdict in ("held", "broken") else "reached"
    store.do(
        "update stretches set status=?, times=times+1, run=?, note=?, at=? where id=?",
        status,
        run,
        note[:300],
        now(),
        id_,
    )


def goes_on(store: Store, project: str, build: str, slots=False) -> bool:
    """Whether the save of the last journey is still the one lying there: any other test since then began a new game over it, unless each kind of test keeps its own (`slots`)."""
    last = store.one(
        "select mode, goal, status from runs where build=? and started is not null"
        + (" and goal like '%\"journey\": true%'" if slots else "")
        + " order by id desc limit 1",
        build,
    )
    return bool(
        last
        and '"journey": true' in (last["goal"] or "")
        and store.one("select 1 x from stretches where project=? and status in ('held','reached','broken')", project)
    )
