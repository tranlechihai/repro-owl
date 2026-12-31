"""A person beside the test: talking to it, stopping it, playing themselves. And what is measured without any AI. Real small games, real time."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from bench import project
from conftest import FIX
from reproowl.brain import playbook
from reproowl.core import guard
from reproowl.play import compare
from reproowl.scheduler import auto
from test_ai import brain, smart  # noqa: F401


def game(s, kind, bug="", ai=False, person=""):
    """One arcade game as a build of its own project."""
    name = f"{kind}-{bug or 'clean'}"
    project(s.home, kind, bug, name)
    if ai:
        f = s.home / "games" / name / "profile.yaml"
        f.write_text(f.read_text().replace('mode: "off"', 'mode: "auto"'))
    s.store.insert(
        "builds",
        id=name,
        project=name,
        command=[sys.executable, str(FIX / "arcade.py")],
        args=["--person", person] if person else [],
        fault=bug,
        commit_id="",
        created="2026-01-01T00:00:00+07:00",
    )
    return name


def begin(s, name, seconds=30, mode="test", **more):
    return s.runner.start(
        name,
        name,
        mode,
        options={"wish": "", "checks": ["ui", "perf"], "devices": [], "seconds": seconds, "changed": [], **more},
    )["run_id"]


async def until(what, seconds=15):
    for _ in range(int(seconds / 0.05)):
        if value := await what():
            return value
        await asyncio.sleep(0.05)
    raise AssertionError("it did not come to that")


async def live(s, run):
    return next((x for x in (await s.http.get("/api/live")).json() if x["run_id"] == run and x["facts"]), None)


async def steer(s, run, what):
    r = await s.http.post(f"/api/runs/{run}/steer/{what}")
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------- no AI


async def test_without_an_ai_a_test_still_finds_what_can_be_measured_and_the_retest_agrees(service):
    name = game(service, "rpg", "format")
    r = await service.finish(begin(service, name, 14))
    assert r["status"] == "COMPLETED" and [(f["title"][:4], f["verdict"]) for f in r["found"]] == [("Chữ ", "FAIL")], r[
        "found"
    ]
    again = (await service.http.post(f"/api/issues/{r['found'][0]['id']}/retest", json={})).json()["run_id"]
    await service.finish(again)
    issue = (await service.http.get(f"/api/issues/{r['found'][0]['id']}")).json()
    assert issue["retests"][-1]["outcome"] == "still_there"
    service.store.update("builds", name, fault="")  # the fix
    await service.finish((await service.http.post(f"/api/issues/{issue['id']}/retest", json={})).json()["run_id"])
    assert (await service.http.get(f"/api/issues/{issue['id']}")).json()["status"] == "not_seen"


async def test_a_crash_is_written_down_and_the_test_goes_on(service, monkeypatch):
    import arcade

    r = await service.finish(begin(service, game(service, "crashy"), 12))
    assert "crashy" in arcade.KINDS and r["status"] == "COMPLETED"
    assert [f["severity"] for f in r["found"]] == ["P0"] and "tự thoát" in r["found"][0]["title"]
    assert r["attempts"]["AI-TEST"][0]["data"]["launches"] > 1 and len(r["attempts"]["AI-TEST"]) == 1


async def test_ending_early_keeps_what_was_found(service):
    run = begin(service, game(service, "rpg", "format"), 300)
    await until(lambda: _found(service, run), 25)
    await steer(service, run, "finish")
    r = await service.finish(run, 15)
    assert r["status"] == "COMPLETED" and r["found"]


async def _found(s, run):
    return (x := await live(s, run)) and x["found"]


# ---------------------------------------------------------------- a hand on the wheel


async def test_a_pause_stops_the_game_and_the_clock(service):
    run = begin(service, game(service, "idle"), 8)
    await until(lambda: live(service, run))
    await steer(service, run, "hold")
    await asyncio.sleep(3)  # a press on its way is let through
    a = await live(service, run)
    await asyncio.sleep(9)  # longer than the whole test was given
    b = await live(service, run)
    assert a["held"] and b["held"] and a["facts"] == b["facts"]
    await steer(service, run, "go")
    r = await service.finish(run)
    assert r["status"] == "COMPLETED" and sum(m["moves"] for m in r["attempts"]["AI-TEST"][0]["data"]["missions"]) > 3


async def test_what_the_developer_says_is_done_at_once_or_kept_in_mind(smart):  # noqa: F811
    name = game(smart, "rpg", ai=True)
    smart.script(
        play=["Bag", "Leave"],
        missions={"missions": [{"card": "", "goal": "look around", "until": [], "right": "", "why": "x"}] * 1},
        about={"about": "rpg", "loop": "x", "screens": [], "risks": []},
        kind={"say": "Tôi thử ngay", "kind": "task", "goal": "open the shop", "until": [], "right": ""},
    )
    run = begin(smart, name, 40)
    await until(lambda: live(smart, run))
    assert (await smart.http.post(f"/api/runs/{run}/tell", json={"text": "mở shop đi"})).status_code == 200
    talk = await until(lambda: _talk(smart, run, 2))
    assert [t["who"] for t in talk[:2]] == ["you", "owl"] and talk[1]["text"] == "Tôi thử ngay"
    smart.script(play=["done"], kind={"say": "Nhớ rồi", "kind": "hint", "goal": "", "until": [], "right": ""})
    await until(lambda: _talk(smart, run, 3), 30)  # says how the task went
    smart.script(play=["Hunt", "Attack"], kind={"say": "Nhớ rồi", "kind": "hint", "goal": "", "until": [], "right": ""})
    await smart.http.post(f"/api/runs/{run}/tell", json={"text": "Guard luôn mất máu, đúng ý đồ"})
    await until(lambda: _asked("SAYS (follow it): Guard luôn"), 20)
    await steer(smart, run, "finish")
    await smart.finish(run)


async def _talk(s, run, n):
    x = await live(s, run)
    return x and len(x["talk"]) >= n and x["talk"]


async def _asked(text):
    from reproowl import paths

    f = paths.home() / "asked.txt"
    return f.exists() and text in f.read_text()


async def test_a_person_plays_and_every_press_becomes_the_way_to_the_problem(service):
    name = game(service, "rpg", "trap", person="Shop,Leave,Bag")
    service.store.update("builds", name, fault="format")
    run = begin(service, name, 60, "watch")
    await until(lambda: _found(service, run), 15)
    await asyncio.sleep(1)
    await steer(service, run, "finish")
    r = await service.finish(run)
    issue = (await service.http.get(f"/api/issues/{r['found'][0]['id']}")).json()
    presses = [next(iter(s["tap"].values())) for s in issue["recipe"]["path"] if "tap" in s]
    assert r["status"] == "COMPLETED" and presses[0] == "Shop" and "%s" in issue["title"]
    back = await service.finish(
        (await service.http.post(f"/api/issues/{issue['id']}/retest", json={})).json()["run_id"]
    )  # walked again without a person
    assert not (why := back["attempts"]["AI-RECHECK"][0]["reason"]), (why, issue["recipe"])
    assert (await service.http.get(f"/api/issues/{issue['id']}")).json()["retests"][-1]["outcome"] == "still_there"


async def test_the_controls_can_be_taken_in_the_middle_and_given_back(service):
    run = begin(service, game(service, "rpg", person="Bag"), 14)
    await until(lambda: live(service, run))
    await steer(service, run, "hands")
    assert (await live(service, run))["hands"] == "person"
    await until(lambda: _did(service, run), 6)
    await steer(service, run, "go")
    x = await live(service, run)
    assert x["hands"] == "owl" and not x["held"]
    assert (await service.finish(run))["status"] == "COMPLETED"


async def _did(s, run):
    return any(t.get("you") for t in (await live(s, run) or {"thoughts": []})["thoughts"])


# ---------------------------------------------------------------- after the code changed


async def test_it_tests_by_itself_only_when_asked_and_nobody_is_in_the_way(service, monkeypatch):
    from reproowl.targets import editors

    folder = service.home / "Cafe"
    (folder / "Assets").mkdir(parents=True)
    script = folder / "Assets/Serve.cs"
    script.write_text("a")
    name = game(service, "cafe")
    f = service.home / "games" / name / "profile.yaml"
    f.write_text(f.read_text() + f"source: {{path: '{folder}'}}\n")
    started, here = [], {"busy": False, "idle": 5}
    a = auto.Auto(service.store, lambda *x: started.append(x) or "r9", lambda p: here["busy"])
    monkeypatch.setattr(auto, "STABLE", 0.2)
    monkeypatch.setattr(auto, "idle", lambda: here["idle"])
    a.turn(name, True, 3)
    assert await a.look(name) == "Đang chờ code đổi" and await a.look(name) == "Đang chờ code đổi"
    script.write_text("b!")
    assert "Chờ sửa xong" in await a.look(name)
    await asyncio.sleep(0.3)
    assert "Chờ mở Unity" in await a.look(name)
    editor = type("E", (), {"state": "ready", "mine": False, "errors": "CS1002"})()
    monkeypatch.setitem(editors.Editor.open, name, editor)
    assert "biên dịch" in await a.look(name)
    editor.errors, editor.state = "", "playing"
    assert "Unity rảnh" in await a.look(name)
    editor.state = "ready"
    assert "rời máy" in await a.look(name) and not started
    here["idle"] = 100
    assert "r9" in await a.look(name) and started == [(name, ["Assets/Serve.cs"], "", 3)]
    assert await a.look(name) == "Đang chờ code đổi" and len(started) == 1


# ---------------------------------------------------------------- small parts


def test_layouts_are_compared_by_where_things_stand():
    old = {
        "C/Play": [0.4, 0.8, 0.2, 0.1],
        "C/Gone": [0.1, 0.1, 0.1, 0.1],
        "C/Panel": [0, 0.2, 1, 0.3],
        "C/Panel/Title": [0.3, 0.2, 0.4, 0.05],
        "C/Same": [0.5, 0.5, 0.1, 0.1],
    }
    new = {
        "C/Play": [0.4, 0.9, 0.2, 0.1],
        "C/Panel": [0, 0.3, 1, 0.3],
        "C/Panel/Title": [0.3, 0.3, 0.4, 0.05],
        "C/Same": [0.505, 0.5, 0.1, 0.1],
    }
    said = {c["name"]: c["what"] for c in compare.screen(old, new)}
    assert said == {"Play": "dời xuống 10%", "Gone": "không còn", "Panel": "dời xuống 10%"}


async def test_the_next_test_shows_what_moved(service, monkeypatch):
    name = game(service, "rpg")
    await service.finish(begin(service, name, 5))
    real = compare.load

    def shifted(folder):
        return (
            [
                {**s, "places": {k: [v[0], v[1] - 0.2 * k.endswith("Shop"), *v[2:]] for k, v in s["places"].items()}}
                for s in real(folder)
            ]
            if "/r1/" in str(folder)
            else real(folder)
        )

    monkeypatch.setattr(compare, "load", shifted)
    r = await service.finish(begin(service, name, 5))
    changes = r["attempts"]["AI-TEST"][0]["data"]["changes"]
    assert changes["run"] == "r1" and {c["name"] for s in changes["screens"] for c in s["changes"]} == {"Shop"}


@pytest.mark.parametrize(
    "facts, checks",
    [
        ({"text.Coins": "Coins: NaN"}, {"nan"}),
        ({"text.Mode": "Infinity Mode"}, set()),
        ({"text.X": "Damage: -Infinity"}, {"nan"}),
        ({"text.Text (3)": "Coins: -5"}, {"negative"}),
        ({"text.Weather": "Temperature: -5°"}, set()),
        ({"text.Offer": "Price -20%"}, set()),
        ({"goldDelta": -20}, set()),
        ({"gold": -20}, {"negative"}),
        ({"text.Tip": "Hi {0}!"}, {"raw"}),
        ({"text.Tip": "MENU_PLAY_NOW"}, {"raw"}),
        ({"text.Tip": "GAME OVER"}, set()),
        ({"text.E": "Energy 3/8"}, set()),
    ],
)
def test_only_what_is_surely_wrong_is_called_wrong(facts, checks):
    assert {f["check"] for f in guard.faults(facts)} == checks


def test_every_kind_of_game_has_its_cards():
    assert len(playbook.genres()) == 12 and all(
        4 <= len(playbook.of([g])) - len(playbook.of([])) <= 12 for g in playbook.genres()
    )


async def test_the_kind_of_game_can_be_said_and_cards_keep_their_last_result(service):
    assert (await service.http.post("/api/prefs", json={"project_id": "toy", "genre": ["nothing"]})).status_code == 400
    c = (await service.http.post("/api/prefs", json={"project_id": "toy", "genre": ["puzzle"]})).json()
    assert c["kinds"] == ["puzzle"] and c["cards"][0]["book"] == "puzzle"
    playbook.record(service.store, "toy", c["cards"][0]["id"], None, "broken", "kẹt")
    playbook.record(service.store, "toy", c["cards"][0]["id"], None, "held")
    assert (await service.http.get("/api/coverage", params={"project": "toy"})).json()["cards"][0]["last"][
        "outcome"
    ] == "held"


async def test_a_card_is_played_drilled_and_weighed(smart):  # noqa: F811
    name = game(smart, "rpg", "xp", ai=True)
    smart.store.insert(
        "knowledge",
        project=name,
        data=json.dumps({"about": "rpg", "loop": "hunt", "facts": {"text.Top/XP": "XP 0"}}),
        at="2026-01-01",
    )
    smart.script(
        play=["Hunt", "Attack", "Attack", "Attack", "Take", "done"],
        main={"main": "rpg", "also": "rpg"},
        missions={
            "missions": [
                {
                    "card": "common.reopen",
                    "goal": "win one fight, then close the game",
                    "until": [],
                    "right": "xp stays",
                    "why": "save",
                }
            ]
        },
    )
    assert playbook.card("common.reopen"), [c["id"] for c in playbook.of([])]
    r = await smart.finish(begin(smart, name, 40), 60)
    assert [(f["verdict"], f["severity"]) for f in r["found"]] == [("FAIL", "P0")] and "XP" in r["found"][0]["title"], (
        r["found"]
    )
    c = (await smart.http.get("/api/coverage", params={"project": name})).json()
    assert (
        c["kinds"] == ["rpg"]
        and next(x for x in c["cards"] if x["id"] == "common.reopen")["last"]["outcome"] == "broken"
    )


async def test_a_test_that_never_played_does_not_call_the_game_fine(smart):  # noqa: F811
    r = await smart.finish(begin(smart, game(smart, "rpg", ai=True), 5))  # too little time for even one mission
    assert r["cases"][0]["verdict"] == "BLOCKED"


def test_a_working_claude_session_keeps_the_editor_to_itself(tmp_path):
    from reproowl.scheduler import auto

    source, root = Path("/Volumes/G S/My_Game"), tmp_path
    assert auto.coder(source, root) == 999
    folder = root / "-Volumes-G-S-My-Game"
    folder.mkdir()
    (folder / "a.jsonl").write_text("{}")
    assert auto.coder(source, root) < 5
