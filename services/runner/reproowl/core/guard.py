"""
What can be known to be wrong without anyone's opinion: a number that is no number, a purse below zero, words a player was never meant
to read, progress that is gone after a restart. Read from every state the game reports, so it needs no AI and costs no turn.
"""

import re
import time

# What a value is, judged by the words in its name. A name that also speaks of a difference or a price is left alone: those may be below zero.
ROLES = {
    "money": {
        "coin",
        "gold",
        "gem",
        "cash",
        "money",
        "diamond",
        "currency",
        "wallet",
        "credit",
        "ruby",
        "crystal",
        "token",
        "xu",
        "vang",
    },
    "lives": {"life", "live", "heart", "energy", "stamina", "hp", "health", "mana", "ticket", "mang"},
    "progress": {"level", "stage", "chapter", "star", "xp", "exp", "trophy", "prestige"},
    "count": {
        "move",
        "ammo",
        "bullet",
        "left",
        "remaining",
        "count",
        "quantity",
        "stock",
        "inventory",
        "waiting",
        "card",
        "luot",
    },
}
NOT = {
    "delta",
    "change",
    "diff",
    "difference",
    "offset",
    "profit",
    "income",
    "price",
    "cost",
    "reward",
    "bonus",
    "gain",
    "spend",
    "pos",
    "position",
    "speed",
    "angle",
    "index",
    "id",
    "hash",
    "temperature",
    "karma",
    "discount",
    "off",
    "need",
    "next",
    "target",
    "goal",
}
KEPT = ("money", "progress")  # what a player owns: it must not shrink by itself
SITTING = 2.0  # seconds something must stay before it counts: a "-50" that floats up from the purse is no debt

_NUMBER = re.compile(r"^(?P<head>\D*?)(?P<sign>[-−]?)(?P<n>\d[\d.,  ]*)\s*(?P<unit>[KMBTkmbt]?)(?P<tail>\D{0,8})$")
_RAW = re.compile(
    r"\{\d+(?::[^}]*)?\}|\{[A-Za-z_]\w*\}|%(?:\d+\$)?[sd]\b|No translation found|^(?:New Text|Sample text)$|^Lorem ipsum|^(?:null|undefined)$|^MISSING\b"
)
_KEY = re.compile(r"^[A-Z]{2,}[A-Z0-9]*(?:_[A-Z0-9]+){2,}$")


def tokens(name: str) -> set[str]:
    words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name.removeprefix("text."))
    return {w.lower() for w in words} | {w.lower()[:-1] for w in words if len(w) > 3 and w.lower().endswith("s")}


def role(name: str, value="") -> str:
    """By its name, or by the word a player reads in front of it: "Coins: 5" in a label called Text (3)."""
    m = _NUMBER.match(re.sub(r"(\d)\s*/\s*\d+\s*$", r"\1", value.strip())) if isinstance(value, str) else None
    t = tokens(name) | (tokens(m["head"] + " " + m["tail"]) if m else set())
    if t & NOT:
        return ""
    return next((r for r, words in ROLES.items() if t & words), "")


def number(value) -> float | None:
    """1250, "1,250", "Coins: 1.2K". None when it is not one plain number (a date, "3/5", a sentence)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value and abs(value) != float("inf") else None
    m = _NUMBER.match(str(value).strip())
    if not m or len(m["head"]) > 18 or m["sign"] and m["head"][-1:].isalnum():
        return None
    digits = re.sub(r"[  ]", "", m["n"]).rstrip(".,")
    digits = re.sub(r"[.,](?=\d{3}(?:\D|$))", "", digits) if not m["unit"] else digits
    if len(re.findall(r"[.,]", digits)) > 1:
        return None
    n = float(digits.replace(",", ".")) * {"": 1, "k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}[m["unit"].lower()]
    return -n if m["sign"] else n


def numbers(facts: dict, roles=None) -> dict:
    """{name: value} for what can be counted, only of the given roles."""
    return {
        k: n
        for k, v in facts.items()
        if (r := role(k, v))
        and (roles is None or r in roles)
        and (n := number(v) if r != "lives" else _left_of(v)) is not None
    }


def _left_of(value) -> float | None:
    """Lives and energy are often shown against their maximum: "Energy 3/8" is 3."""
    return number(re.sub(r"(\d)\s*/\s*\d+\s*$", r"\1", value)) if isinstance(value, str) else number(value)


def _broken(name: str, text: str) -> bool:
    if re.search(r"(?<!\w)-?NaN(?!\w)", text):
        return True
    m = re.search(r"(?<!\w)[-−]?Infinity(?!\w)", text)  # "Infinity Mode" is a name; "Coins: Infinity" is a fault
    return (
        bool(m)
        and len(re.findall(r"[A-Za-zÀ-ỹ]", text[m.end() :])) <= 2
        and (bool(role(name)) or bool(re.search(r"[:=$]\s*$", text[: m.start()])))
    )


def faults(facts: dict, ui: list[dict] = ()) -> list[dict]:
    """Everything wrong in this one state. `sure`: it stands on its own; otherwise a person decides."""
    found = []

    def add(check, name, title, what, severity, sure=True):
        found.append({"check": check, "name": name, "title": title, "what": what, "severity": severity, "sure": sure})

    words = {k: v for k, v in facts.items() if isinstance(v, str)} | {
        f"nút {i['id']}": i["text"] for i in ui if i.get("text") and f"text.{i['id']}" not in facts
    }
    for k, v in words.items():
        if len(v) > 300:
            continue
        name = k.removeprefix("text.")
        if _broken(k, v):
            add("nan", name, f"Số bị hỏng ở {name}: {v[:40]}", f'{name} hiện "{v[:80]}", không phải một con số', "P1")
        elif k.startswith(("text.", "nút ")) and (m := _RAW.search(v.strip())):
            add(
                "raw",
                name,
                f'Chữ chưa được thay: "{v.strip()[:50]}"',
                f'{name} hiện "{v[:120]}", người chơi nhìn thấy {m[0]}',
                "P2",
            )
        elif k.startswith(("text.", "nút ")) and _KEY.match(v.strip()):
            add(
                "raw",
                name,
                f'Hiện mã chữ thay vì chữ: "{v.strip()[:50]}"',
                f'{name} hiện "{v[:80]}", giống mã trong bảng dịch',
                "P2",
                sure=False,
            )
    for k, n in numbers(facts, ("money", "lives", "count")).items():
        name = k.removeprefix("text.")
        if n < 0:
            add(
                "negative", name, f"{name} bị âm: {facts[k]}", f"{name} là {facts[k]}, thứ này không thể ít hơn 0", "P1"
            )
    for k, v in facts.items():
        top = next((facts[m] for m in (f"{k}_max", f"{k}Max", f"max_{k}") if m in facts), None)
        if (
            top is not None
            and (a := number(v)) is not None
            and (b := number(top)) is not None
            and a > b
            and role(k) != "lives"
        ):
            add("over", k, f"{k} vượt mức tối đa: {v}/{top}", f"{k} là {v} trong khi tối đa là {top}", "P2", sure=False)
    return found


def lost(before: dict, after: dict) -> dict:
    """What a player owned and no longer has: {name: (then, now)}. Only names seen both times can speak."""
    a, b = numbers(before, KEPT), numbers(after, KEPT)
    return {k: (v, b[k]) for k, v in a.items() if k in b and b[k] < v}


class Guard:
    """Reports a fault once, and only when it is still there a moment later."""

    def __init__(self, sitting=SITTING):
        self.sitting, self.first, self.said, self.marks = sitting, {}, set(), {}

    def _needs(self, key) -> float:
        return self.sitting * (
            0.25 if key[0] in ("raw", "nan") else 1
        )  # words never pass through a wrong value on their way to the right one

    def look(self, facts: dict, ui: list[dict] = (), mark=None) -> list[dict]:
        """`mark`: where things stand now. A fault carries the one from the moment it showed up."""
        now, all_ = time.monotonic(), {(f["check"], re.sub(r"#\d+$", "", f["name"])): f for f in faults(facts, ui)}
        self.first = {k: self.first.get(k, now) for k in all_}
        self.marks = {k: self.marks.get(k, mark) for k in all_}
        ripe = [k for k in all_ if k not in self.said and now - self.first[k] >= self._needs(k)]
        self.said |= set(ripe)
        return [all_[k] | {"mark": self.marks[k]} for k in ripe]

    def pending(self) -> float:
        """Something looks wrong but is too fresh to count: how long to keep still and see whether it stays."""
        now = time.monotonic()
        return max((self._needs(k) - (now - t) for k, t in self.first.items() if k not in self.said), default=0)
