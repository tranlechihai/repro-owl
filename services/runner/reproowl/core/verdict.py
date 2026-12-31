"""Verdicts. A case is never PASS because the job finished; it is PASS because every approved rule was seen to hold."""

import hashlib
import json

PASS, FAIL, REVIEW, BLOCKED, SKIP = "PASS", "FAIL", "REVIEW", "BLOCKED", "SKIP"
ORDER = [FAIL, BLOCKED, REVIEW, PASS]
# Who stands behind a rule. A draft can only raise a question, never fail or pass a build.
BINDING = {"approved", "documented"}


def of_check(observed: bool | None, approval: str) -> str:
    if observed is None:
        return BLOCKED
    if approval not in BINDING:
        return REVIEW
    return PASS if observed else FAIL


def of_case(results: list[str], blocked: bool = False) -> str:
    seen = set(results) | ({BLOCKED} if blocked else set())
    if FAIL in seen:
        return FAIL
    if seen == {SKIP}:
        return SKIP
    if not seen - {SKIP}:
        return BLOCKED  # nothing was checked: not a pass
    return next(v for v in ORDER if v in seen)


def signature(project: str, case: str, rule: str, scene: str, observed: dict) -> str:
    text = json.dumps([project, case, rule, scene, observed], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]
