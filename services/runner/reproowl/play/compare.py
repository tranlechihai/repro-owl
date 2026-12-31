"""Two tests of one game, screen by screen and phone by phone: what moved, what grew, what is gone. Compared by where things stand, not by pixels, so moving pictures make no noise."""

import json
import re
from pathlib import Path

MOVED, SIZED = 0.02, 0.15  # of the screen; of its own size
MOST = 40


def tidy(path: str) -> str:
    return re.sub(r"\(Clone\)|\s\(\d+\)", "", path)


def alike(a: dict, b: dict) -> float:
    x, y = {tidy(k) for k in a}, {tidy(k) for k in b}
    return len(x & y) / max(1, len(x | y))


def screen(old: dict, new: dict) -> list[dict]:
    """{path: [x, y, w, h]} twice -> what a person would call different."""
    changes = []
    for path in dict.fromkeys([*old, *new]):
        a, b, name = old.get(path), new.get(path), path.split("/")[-1]
        if a is None or b is None:
            changes.append(
                {
                    "kind": "new" if a is None else "gone",
                    "object": path,
                    "name": name,
                    "old": a,
                    "new": b,
                    "what": "mới có" if a is None else "không còn",
                }
            )
            continue
        said = []
        dx, dy = (b[0] + b[2] / 2) - (a[0] + a[2] / 2), (b[1] + b[3] / 2) - (a[1] + a[3] / 2)
        if max(abs(dx), abs(dy)) > MOVED:
            said.append(
                "dời "
                + " và ".join(
                    filter(
                        None,
                        (
                            f"{'xuống' if dy > 0 else 'lên'} {abs(dy) * 100:.0f}%" if abs(dy) > MOVED else "",
                            f"sang {'phải' if dx > 0 else 'trái'} {abs(dx) * 100:.0f}%" if abs(dx) > MOVED else "",
                        ),
                    )
                )
            )
        for i, word in ((2, "ngang"), (3, "cao")):
            if a[i] > 0.01 and abs(b[i] / a[i] - 1) > SIZED:
                said.append(f"{'to' if b[i] > a[i] else 'nhỏ'} {abs(b[i] / a[i] - 1) * 100:.0f}% chiều {word}")
        if said:
            changes.append({"kind": "moved", "object": path, "name": name, "old": a, "new": b, "what": ", ".join(said)})
    # A page that slid as one is one change, not thirty.
    moved = [c for c in changes if c["kind"] == "moved"]
    for c in moved:
        parent = next(
            (p for p in moved if p is not c and c["object"].startswith(p["object"] + "/") and p["what"] == c["what"]),
            None,
        )
        c["with"] = parent is not None
    return [c for c in changes if not c.pop("with", False)][:MOST]


def runs(before: list[dict], after: list[dict]) -> list[dict]:
    """Two lists of swept screens ({screen, scene, device, shot, places}) -> the screens that differ, with both pictures."""
    result, used = [], set()
    for b in after:
        if not b.get("places"):
            continue
        best = max(
            (
                (alike(a["places"], b["places"]), n)
                for n, a in enumerate(before)
                if a.get("places") and a.get("scene") == b.get("scene") and a["device"] == b["device"] and n not in used
            ),
            default=(0, -1),
        )
        if best[0] < 0.6:  # not the same screen: nothing to compare with
            continue
        used.add(best[1])
        a = before[best[1]]
        changes = screen(a["places"], b["places"])
        result.append(
            {"screen": b["screen"], "device": b["device"], "old": a["shot"], "new": b["shot"], "changes": changes}
        )
    return result


def save(folder: Path, swept: list[dict]):
    (folder / "screens.json").write_text(json.dumps(swept, ensure_ascii=False), "utf-8")


def load(folder: Path) -> list[dict]:
    file = folder / "screens.json"
    return json.loads(file.read_text("utf-8")) if file.exists() else []


def latest(store, project: str, run: int, folder: str) -> tuple[int, Path] | None:
    """The test before this one that looked at screens."""
    for a in store.all(
        "select a.run, a.folder from attempts a join runs r on r.id=a.run where r.project=? and a.case_id='AI-TEST' and a.run<? order by a.id desc limit 12",
        project,
        run,
    ):
        if (Path(a["folder"]) / "screens.json").exists():
            return a["run"], Path(a["folder"])
    return None
