"""
What an experienced tester would try in a game of this kind. Each card is one situation with the answer to "how would I know it is broken":
the AI finds the way there, and where a drill is named the runner does the rest by itself and measures.
"""

from functools import lru_cache

import yaml

from reproowl import paths
from reproowl.core.store import Store, now

COMMON = "common"
DRILLS = {"", "relaunch", "interrupt", "double"}


@lru_cache
def books() -> dict[str, dict]:
    result = {}
    for file in sorted((paths.ROOT / "skills/genres").glob("*.yaml")):
        b = yaml.safe_load(file.read_text("utf-8"))
        for c in b["cards"]:
            c.setdefault("drill", "")
            c.setdefault("source", "")
            c["book"] = b["id"]
            missing = {"id", "title", "goal", "right", "why", "severity"} - c.keys()
            if missing or c["drill"] not in DRILLS or c["severity"] not in ("P0", "P1", "P2", "P3"):
                raise ValueError(f"{file.name}, {c.get('id')}: {', '.join(missing) or 'drill or severity'}")
        result[b["id"]] = b
    ids = [c["id"] for b in result.values() for c in b["cards"]]
    if len(ids) != len(set(ids)):
        raise ValueError("two cards share an id")
    return result


def genres() -> list[str]:
    return [k for k in books() if k != COMMON]


def of(kinds: list[str]) -> list[dict]:
    """The cards for a game: its own kinds first, then what holds for every game."""
    return [c for k in [*(k for k in kinds if k in books()), COMMON] for c in books()[k]["cards"]]


def card(id_: str) -> dict | None:
    return next((c for b in books().values() for c in b["cards"] if c["id"] == id_), None)


def record(store: Store, project: str, id_: str, run: int | None, outcome: str, note=""):
    """held: tried, and it was right. broken: it was not. unclear: got there but could not tell. missed: never got there."""
    store.insert("cards", project=project, card=id_, run=run, outcome=outcome, note=note[:300], at=now())


def coverage(store: Store, project: str, kinds: list[str]) -> list[dict]:
    """Every card of this game with what came of it last."""
    last = {
        r["card"]: r
        for r in store.all(
            "select card, run, outcome, note, at, (select count(*) from cards b where b.project=a.project and b.card=a.card) times from cards a where id in (select max(id) from cards where project=? group by card)",
            project,
        )
    }
    return [
        {
            **{k: c[k] for k in ("id", "title", "why", "severity", "drill", "right", "source", "book")},
            "last": last.get(c["id"]),
        }
        for c in of(kinds)
    ]
