"""
What the AI reads before it answers: cards about games, testing, pictures, engines and real life (skills/knowledge), the testers' cards of each genre, and
the documents and texts of the very game under test. The model is weak on games, so the few cards that fit the moment are looked up and put into its question.
Looked up by words (SQLite FTS5, BM25), so it needs no second model and no memory to speak of.
"""

import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path

from reproowl import paths
from reproowl.brain import playbook

COMMON = (
    "the a an is are was were be been being of to in on at by for with and or not no it its this that these those there here as from into up down out over under then than so if when while what which who how why do does did done has have had can could should would will may must one two you your my me we they them he she his her i "
    "game games player players screen press pressed tap taps button buttons play picture thing things something nothing now next go goes went get got make made see seen look looks very more most some any all each other also just only"
)
STOP = frozenset(COMMON.split())
TITLE = 5.0  # a word in a card's title says far more than one in its text


def cards(text: str, book: str) -> list[dict]:
    """The parts of a document, one per heading. Long ones are cut, so that a card is never more than a mouthful."""
    out = []
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    for part in re.split(r"(?m)^(?=#{1,4} )", text):
        head, _, body = part.partition("\n")
        source = (re.search(r"(?m)^Source: (\S+)", body) or [None, ""])[1]
        body = re.sub(r"\s+", " ", re.sub(r"(?m)^Source: .*$", "", body)).strip()
        for k in range(0, len(body), 900):
            if len(body[k : k + 900]) > 40:
                out.append(
                    {
                        "title": head.lstrip("# ").strip()[:120],
                        "body": body[k : k + 900],
                        "book": book,
                        "source": source,
                    }
                )
    return out


@lru_cache
def general() -> tuple:
    found = [
        c for f in sorted((paths.ROOT / "skills/knowledge").glob("*.md")) for c in cards(f.read_text("utf-8"), f.stem)
    ]
    for name, b in playbook.books().items():
        if b.get("signs") or b.get("sight"):
            found.append(
                {
                    "title": f"Kind of game: {name}",
                    "body": f"{b.get('signs', '')}. {b.get('sight', '')}".strip(),
                    "book": "genre",
                    "source": "",
                }
            )
    return tuple(tuple(c.values()) for c in found)


class Shelf:
    """All cards that hold for one game, ready to be searched."""

    def __init__(self, own: list[dict] = ()):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute(
            'create virtual table card using fts5(title, body, book unindexed, source unindexed, tokenize="porter unicode61 remove_diacritics 2")'
        )
        self.db.executemany(
            "insert into card values(?,?,?,?)",
            [*general(), *(tuple(c[k] for k in ("title", "body", "book", "source")) for c in own)],
        )

    def find(self, question: str, most=3, books: tuple = ()) -> list[dict]:
        """The cards that fit best, best first; none when nothing really fits."""
        asked = [w for w in dict.fromkeys(re.findall(r"[^\W_]{2,}", question.lower())) if w not in STOP][:60]
        if not asked:
            return []
        only = f" and book in ({','.join('?' * len(books))})" if books else ""
        with self.lock:
            rows = self.db.execute(
                f"select title, body, book, source, bm25(card, {TITLE}, 1.0) from card where card match ?{only} order by 5 limit ?",
                (" OR ".join(f'"{w}"' for w in asked), *books, most * 2),
            ).fetchall()
        best = rows[0][4] if rows else 0
        return [
            {"title": t, "body": b, "book": k, "source": s}
            for t, b, k, s, score in rows
            if score < -1.5 and score <= best * 0.45
        ][:most]


_shelves: dict[str, tuple] = {}


def shelf(project: str, own=tuple, stamp="") -> Shelf:
    """The shelf of a game. `own` gives (name, text) of what its folder or its build says about it; called again only when `stamp` changes."""
    if project not in _shelves or _shelves[project][0] != stamp:
        _shelves[project] = (
            stamp,
            Shelf(
                [
                    c
                    for name, text in own()
                    for c in cards(text if text.lstrip().startswith("#") else f"# {name}\n{text}", "own")
                ]
            ),
        )
    return _shelves[project][1]


def read(found: list[dict], longest=1500) -> str:
    """Cards as they go into a question."""
    out, left = [], longest
    for c in found:
        line = f"- {c['title']}: {c['body']}"[:left]
        if len(line) < 60:
            break
        out.append(line)
        left -= len(line)
    return (
        "WHAT EXPERIENCED TESTERS KNOW (use what fits this moment, ignore the rest):\n" + "\n".join(out) if out else ""
    )


def documents(source: str) -> list[tuple[str, str]]:
    from reproowl.brain import journey

    folder = Path(source or "/nonexistent")
    return [(d["name"], d["text"]) for d in journey.material(folder)["docs"]] if folder.is_dir() else []
