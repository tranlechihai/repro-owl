"""The small language cases use to talk about what was observed: `quest.step == DtHall`, `board.message ~ đứt`."""

import re

import yaml

_LINE = re.compile(r"^\s*([\w.\-]+)\s*(==|!=|>=|<=|>|<|!~|~)\s*(.*?)\s*$", re.S)
MISSING = object()


class BadAssertion(ValueError):
    pass


def parse(line: str):
    m = _LINE.match(line)
    if not m:
        raise BadAssertion(f"cannot read assertion: {line!r}")
    name, op, raw = m.groups()
    value = raw if raw.startswith("$") else yaml.safe_load(raw) if raw else ""
    if op in ("~", "!~"):
        re.compile(str(value))
    return name, op, "" if value is None else value


def holds(line: str, facts: dict, memory: dict | None = None):
    """(verdict, observed). The verdict is None when the fact was never observed: unknown is not false."""
    name, op, want = parse(line)
    if isinstance(want, str) and want.startswith("$"):
        slot, _, key = want[1:].partition(".")
        want = (memory or {}).get(slot, {}).get(key or name, MISSING)
        if want is MISSING:
            return None, facts.get(name)
    got = facts.get(name, MISSING)
    if got is MISSING:
        return None, None
    if op == "==":
        return got == want, got
    if op == "!=":
        return got != want, got
    if op == "~":
        return re.search(str(want), str(got)) is not None, got
    if op == "!~":
        return re.search(str(want), str(got)) is None, got
    try:
        a, b = float(got), float(want)
    except (TypeError, ValueError):
        return None, got
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op], got


def judge(lines: list[str], facts: dict, memory: dict | None = None):
    """(True | False | None, observations). Any clear no wins over unknown."""
    seen, verdicts = {}, []
    for line in lines:
        ok, got = holds(line, facts, memory)
        verdicts.append(ok)
        seen[parse(line)[0]] = got
    return (False if False in verdicts else None if None in verdicts else True), seen


def said_so(facts: dict) -> dict:
    """What the AI is shown. That the engine's clock runs does not say that no pause menu is open, so `paused` is told only when it is true."""
    return {k: v for k, v in facts.items() if v not in (None, "") and not (k == "paused" and v is False)}
