"""Walking with a stick on the screen, and not blaming the game for what the tester got wrong."""

import json

import pytest
from reproowl.brain import journey, mind
from reproowl.core import facts
from reproowl.play import pilot
from test_ai import brain, smart  # noqa: F401
from test_live import begin, game

ABOUT = {"about": "walk to the door", "loop": "x", "screens": [], "risks": []}
CANNOT = {
    "about": "walking",
    "because": "không đổi",
    "real": True,
    "title": "Không đi được",
    "expected": "đi",
    "observed": "đứng yên",
    "severity": "P1",
}


async def _walk(s, bug, push="hold Move stick up"):
    name = game(s, "sticks", bug, ai=True)
    s.script(
        play=["Enter", push],
        missions={
            "missions": [
                {
                    "card": "",
                    "goal": "reach the door",
                    "until": ['text.Title == "Door reached"'],
                    "right": "",
                    "why": "x",
                }
            ]
        },
        about=ABOUT,
        real=CANNOT,
    )
    r = await s.finish(begin(s, name, 45, checks=[]), 90)
    return r, (await s.http.get(f"/api/issues?project={name}")).json(), (s.home / "home/asked.txt")


async def test_a_stick_is_held_long_enough_to_get_there(smart):  # noqa: F811
    r, found, asked = await _walk(smart, "")
    missions = r["attempts"]["AI-TEST"][0]["data"]["missions"]
    assert missions and any(m["moves"] for m in missions), missions
    assert "the player walked, the view moved" in asked.read_text()
    reached = [
        e
        for f in (smart.home / "home").rglob("events.jsonl")
        for e in f.read_text().splitlines()
        if "Door reached" in e
    ]
    assert reached and not found


async def test_trying_again_is_never_taken_away_and_a_box_that_opens_is_seen(smart):  # noqa: F811
    """As in a real run: the only way on was dropped after two rounds, and "Main menu" was called dead though its box had opened."""
    s = smart
    name = game(s, "guard", "", ai=True)
    s.script(
        play=["Enter", "Go", "Retry"] * 40,
        missions={
            "missions": [
                {
                    "card": "",
                    "goal": "get past the guard",
                    "until": ['text.Title == "Past the guard"'],
                    "right": "",
                    "why": "x",
                }
            ]
        },
        about=ABOUT,
        real=CANNOT,
    )
    r = await s.finish(begin(s, name, 60, checks=[]), 100)
    said = (s.home / "home/asked.txt").read_text()
    assert [
        e for f in (s.home / "home").rglob("events.jsonl") for e in f.read_text().splitlines() if "Past the guard" in e
    ], r["attempts"]["AI-TEST"][0]["data"]["missions"]
    assert "now to press" in said and "ended up back here" in said and "GOING ROUND IN CIRCLES: press button" in said


async def test_caught_again_it_neither_asks_to_walk_forever_nor_lets_the_guard_come_while_it_thinks(smart):  # noqa: F811
    """As in a real run: twelve walks were asked for and refused while "Try again" had been dropped, and each new try was lost while the AI still thought."""
    s = smart
    name = game(s, "patrol", "", ai=True)
    s.script(
        play=["Enter", *["wait", "walk on"] * 40],
        missions={
            "missions": [
                {
                    "card": "",
                    "goal": "get past the guard",
                    "until": ['text.Title == "Past the guard"'],
                    "right": "",
                    "why": "x",
                }
            ]
        },
        about=ABOUT,
        real=CANNOT,
    )
    await s.finish(begin(s, name, 60, checks=[]), 100)
    lines = [json.loads(e) for f in (s.home / "home").rglob("events.jsonl") for e in f.read_text().splitlines()]
    refused = [e for e in lines if e.get("reason") == "cannot_steer"]
    assert len(refused) <= 4 and any("Past the guard" in json.dumps(e) for e in lines), [
        e.get("do") for e in lines if e["kind"] == "think"
    ]


async def test_a_level_come_back_to_is_mapped_again(smart):  # noqa: F811
    """As in a real run: after a scene in between every walk was refused, for the map belonged to the body that was gone."""
    s = smart
    name = game(s, "depot", "moved", ai=True)
    s.script(
        play=["Enter", *["walk on"] * 10],
        missions={"missions": [{"card": "", "goal": "look around", "until": [], "right": "", "why": "x"}]},
        about=ABOUT,
        real=CANNOT,
    )
    r = await s.finish(begin(s, name, 30, checks=[]), 80)
    assert any(lv["walked"] > 0 for lv in r["attempts"]["AI-TEST"][0]["data"]["levels"])


async def test_a_dial_that_is_only_drawn_is_turned_on(smart):  # noqa: F811
    """As in a real run: the ring turned, no value said so, and the button was given up after two presses."""
    s = smart
    name = game(s, "dial", "", ai=True)
    s.script(
        play=["Enter"] + ["Turn"] * 6 + ["Try"],
        missions={
            "missions": [
                {"card": "", "goal": "open the lock", "until": ['text.Title == "Open"'], "right": "", "why": "x"}
            ]
        },
        about=ABOUT,
        real=CANNOT,
    )
    await s.finish(begin(s, name, 45, checks=[]), 90)
    assert (
        "no value changed, but the picture did, halfway down, in the middle" in (s.home / "home/asked.txt").read_text()
    )
    assert [e for f in (s.home / "home").rglob("events.jsonl") for e in f.read_text().splitlines() if '"Open"' in e]


def test_numbered_texts_are_told_by_their_words(monkeypatch):
    p = pilot.Pilot()
    p._facts = lambda: {"coins": 3, "text.Text": "RUN", "text.Text#2": "A", "text.Text#3": "B"}
    p._scene = lambda: ([0, 0, 0], {})
    said = p._effect({"coins": 2, "text.Text": "A", "text.Text#2": "B", "text.Text#3": "Old"}, ([0, 0, 0], {}))
    assert said == 'coins: 2 → 3; now to read: "RUN"; no longer to read: "Old"'


async def test_a_stick_nobody_answers_is_never_said_to_be_the_games_fault(smart):  # noqa: F811
    _, found, _ = await _walk(smart, "deaf")
    assert not [i for i in found if i["check_id"] == "logic" or "đi được" in i["title"]], [i["title"] for i in found]


@pytest.mark.parametrize(
    "said,real",
    [
        ([("button", True), ("button", True)], True),
        ([("button", True), ("button", False)], False),
        ([("walking", True), ("walking", True)], False),
        ([("reading", True), ("result", True)], False),
        ([("goal", True), ("goal", True)], False),
        ([("looks", True), ("looks", True)], True),
        ([("looks", True), ("looks unseen", True)], False),
    ],
)
async def test_two_readings_have_to_agree_before_a_note_is_a_fault(monkeypatch, said, real):
    answers = [{"about": a.split()[0], "real": r, "title": "t", "shown": a == "looks"} for a, r in said]

    async def ask(self, *a, **k):
        return answers.pop(0)

    monkeypatch.setattr(mind.Mind, "ask", ask)
    monkeypatch.setattr(mind.Mind, "_game", lambda self, p: "")
    assert (await mind.Mind.__new__(mind.Mind).judge_odd(None, "x", [], {}, None))["real"] is real


def test_only_scenes_the_game_is_built_from_can_be_a_finish_line(tmp_path):
    f = tmp_path / "ProjectSettings/EditorBuildSettings.asset"
    f.parent.mkdir()
    f.write_text(
        "  m_Scenes:\n  - enabled: 1\n    path: Assets/Menu.unity\n    guid: a\n  - enabled: 0\n    path: Assets/Old.unity\n  - enabled: 1\n    path: Assets/Yard.unity\n"
    )
    assert journey.scenes(tmp_path) == ["Menu", "Yard"] and journey.scenes(tmp_path / "none") == []


def test_what_is_not_paused_is_not_told():
    assert facts.said_so({"paused": False, "hp": 0, "x": "", "y": None}) == {"hp": 0} and facts.said_so(
        {"paused": True}
    ) == {"paused": True}
