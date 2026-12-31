import json

import pytest
from reproowl.brain import ai
from reproowl.core import contract, facts, profile, verdict
from reproowl.paths import ROOT

SAMPLES = ROOT / "contracts/v1/samples"


@pytest.mark.parametrize("file", sorted((SAMPLES / "valid").glob("*.json")), ids=lambda f: f.stem)
def test_valid_samples(file):
    assert contract.problem(json.loads(file.read_text("utf-8"))) is None


@pytest.mark.parametrize("file", sorted((SAMPLES / "invalid").glob("*.json")), ids=lambda f: f.stem)
def test_invalid_samples(file):
    assert contract.problem(json.loads(file.read_text("utf-8")))


@pytest.mark.parametrize(
    "line,want",
    [
        ("a == 1", True),
        ("a != 1", False),
        ("a >= 2", False),
        ("t ~ đứt", True),
        ("t !~ đứt", False),
        ("b == true", True),
        ("b == false", False),
        ("missing == 1", None),
        ("t > 3", None),
        ("a == $end.a", True),
        ("a == $none.a", None),
    ],
)
def test_facts(line, want):
    assert facts.holds(line, {"a": 1, "t": "chỗ đứt", "b": True}, {"end": {"a": 1}})[0] is want


def test_a_clear_no_wins_over_unknown():
    assert facts.judge(["missing == 1", "a == 2"], {"a": 1})[0] is False
    assert facts.judge(["missing == 1", "a == 1"], {"a": 1})[0] is None


@pytest.mark.parametrize(
    "results,blocked,want",
    [
        (["PASS", "FAIL", "BLOCKED"], False, "FAIL"),
        (["PASS", "BLOCKED", "REVIEW"], False, "BLOCKED"),
        (["PASS", "REVIEW"], False, "REVIEW"),
        (["PASS"], False, "PASS"),
        (["PASS"], True, "BLOCKED"),
        ([], False, "BLOCKED"),
        (["SKIP"], False, "SKIP"),
    ],
)
def test_case_verdict(results, blocked, want):
    assert verdict.of_case(results, blocked) == want


def test_a_draft_rule_never_fails_or_passes():
    assert {verdict.of_check(v, "draft") for v in (True, False)} == {"REVIEW"}
    assert verdict.of_check(None, "approved") == "BLOCKED"


@pytest.mark.parametrize(
    "kind,why",
    [
        ("ok", "mock"),
        ("bad_shape", "bad_shape"),
        ("illegal", "illegal"),
        ("stale", "stale"),
        ("late", "late"),
        ("refuse", "refused"),
        ("lost", "lost: ConnectionError"),
    ],
)
async def test_ai_answers(kind, why):
    action, said = await ai.suggest(
        ai.Mock((kind,)), ai.Request("q", "o1", 1, "goal", ["press A", "press B"], {}), 0.05
    )
    assert (action, said) == ("press A" if kind == "ok" else None, why)


def test_ai_is_off_by_default_and_unknown_is_refused():
    assert ai.provider({}) is None and ai.provider({"mode": False}) is None
    for bad in (
        {"mode": "cloud"},
        {"mode": "local_only", "provider": "../x"},
        {"mode": "local_only", "provider": "absent"},
    ):
        with pytest.raises(ValueError):
            ai.provider(bad)


def test_choosing_cases(home):
    p = profile.load("toy")
    assert [c for c, _ in profile.choose(p, "regression", ["T02"])] == ["T01", "T02"]
    assert dict(profile.choose(p, "recent", None, ["src/door.cs"]))["T01"] == "đụng tới src/door.cs"
    assert dict(profile.choose(p, "recent", None, ["other"]))["T01"] == "nhóm luôn chạy"
    with pytest.raises(profile.BadProfile):
        profile.choose(p, "regression", ["NOPE"])


@pytest.mark.parametrize("name", ["../toy", "TOY", "", "a/b"])
def test_project_ids_are_not_paths(home, name):
    with pytest.raises(profile.BadProfile):
        profile.load(name)


def test_a_profile_uses_only_skills_that_exist(home):
    p = profile.load("toy")
    ready = {s["skill_id"] for s in profile.skills() if s["status"] == "ready"}
    assert all(c.skip or not c.skill or c.skill in ready for c in p.cases.values())


def test_every_step_a_case_may_use_is_really_a_step():
    """A helper that takes a step's name would silently replace it."""
    import inspect

    from reproowl.play.engine import Play

    for step in profile.STEPS:
        method = getattr(Play, "_" + step)
        assert inspect.iscoroutinefunction(method) and list(inspect.signature(method).parameters) == [
            "self",
            "n",
            "body",
        ], step
