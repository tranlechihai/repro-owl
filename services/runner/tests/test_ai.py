"""The AI's part, with a scripted model in place of a real one: what matters is what the runner does with its answers."""

import json
import sqlite3

import pytest
import yaml
from reproowl import paths
from reproowl.brain import ai, mind
from reproowl.core import store

BRAIN = """
import json
from pathlib import Path
from reproowl.brain.ai import LocalAIProvider, example
from reproowl import paths
class Provider(LocalAIProvider):
    name = "scripted"
    def ready(self): return not (paths.home() / "no_model").exists()
    async def think(self, system, user, schema, images=(), max_tokens=400, temperature=0.2):
        fields = schema["properties"]
        script = json.loads((paths.home() / "script.json").read_text())
        seen = paths.home() / "asked.txt"
        seen.write_text((seen.read_text() if seen.exists() else "") + system[:40] + "\\n" + user + "\\n=====\\n")
        if "pick" in fields:
            wants = script["play"]
            want = wants.pop(0) if len(wants) > 1 else wants[0]
            (paths.home() / "script.json").write_text(json.dumps(script))
            if want == "nonsense": return {"text": "hm"}, {}
            if want == "done": return {"why": "xong", "pick": fields["pick"]["enum"][0], "done": True, "odd": ""}, {}
            lines = user.split("ACTIONS:\\n")[1].splitlines()
            pick = next((i for i, l in enumerate(lines) if want in l), 0)
            return {"why": "thử " + want, "pick": fields["pick"]["enum"][pick], "done": False, "odd": ""}, {"prompt": 10, "completion": 5}
        for key, answer in script.items():
            if key in fields:
                if answer == "broken": raise RuntimeError("no answer")
                return answer, {}
        return example(schema), {}
"""
DOOR = {
    "title": "Mở cửa",
    "why": "vì cửa quan trọng",
    "severity": "P1",
    "goal": "open the door",
    "reached_when": ["door.saved == true"],
    "rule": "Chọn đúng thì cửa mở",
    "broken": "Chọn đúng mà cửa không mở",
    "expect": ["door.open == true", "made.up == 3", "không đọc được"],
}


@pytest.fixture
def brain(home, monkeypatch):
    folder = home / "ai"
    folder.mkdir()
    (folder / "local.py").write_text(BRAIN)
    monkeypatch.setenv("REPROOWL_PROVIDERS", str(folder))
    ai._loaded.clear()
    toy = home / "games/toy/profile.yaml"
    toy.write_text(toy.read_text().replace('ai: {mode: "off"}', 'ai: {mode: "auto"}'))
    paths.home().mkdir(parents=True, exist_ok=True)

    def script(**what):
        (paths.home() / "script.json").write_text(json.dumps(what))

    script(play=["Right", "Confirm"])
    yield script
    ai._loaded.clear()


@pytest.fixture
async def smart(brain, service):
    service.script = brain
    return service


async def goal(s, build, until=("door.open == true",), **more):
    return await s.run(build, mode="goal", goal="mở cửa", until=list(until), ai_mode="auto", **more)


async def test_reaching_a_goal_is_judged_by_facts(smart):
    r = await goal(smart, smart.build("b1"))
    assert r["cases"][0]["verdict"] == "PASS"
    thoughts = r["attempts"]["AI-GOAL"][0]["data"]["ai"]["played"][0]
    assert thoughts["reached"] and thoughts["moves"] == 2


async def test_not_reaching_it_says_nothing_about_the_game(smart, monkeypatch):
    smart.script(play=["Wrong"])
    r = await goal(smart, smart.build("b1"), limits={"wall_minutes": 0.15})
    assert r["cases"][0]["verdict"] == "BLOCKED"
    played = r["attempts"]["AI-GOAL"][0]["data"]["ai"]["played"][0]  # running out of time must not lose what was tried
    assert played["moves"] > 0 and not played["reached"]
    assert (await smart.http.get("/api/issues")).json() == []


async def test_time_running_out_while_closing_keeps_the_result(smart, monkeypatch):
    from reproowl.play import engine

    real = engine.Play._finish

    async def slow(self, n):
        import asyncio

        await asyncio.sleep(9)  # longer than the run has left
        await real(self, n)

    monkeypatch.setattr(engine.Play, "_finish", slow)
    r = await goal(smart, smart.build("b1"), limits={"wall_minutes": 0.15})
    assert r["cases"][0]["verdict"] == "PASS"
    assert r["attempts"]["AI-GOAL"][0]["data"]["ai"]["played"][0]["reached"]


async def test_the_ai_saying_done_is_only_a_question(smart):
    smart.script(play=["Right", "done"])
    r = await goal(smart, smart.build("b1"), until=())
    assert r["cases"][0]["verdict"] == "REVIEW"
    assert (await smart.http.get("/api/issues")).json() == []


async def test_a_model_that_talks_nonsense_blocks_the_case(smart):
    smart.script(play=["nonsense"])
    r = await goal(smart, smart.build("b1"))
    assert r["cases"][0]["verdict"] == "BLOCKED" and "3 lần" in r["attempts"]["AI-GOAL"][0]["reason"]


async def test_a_found_way_becomes_a_case_that_needs_no_ai(smart):
    b = smart.build("b1")
    r = await goal(smart, b)
    draft = (await smart.http.post(f"/api/runs/{r['run_id']}/keep")).json()["draft"]
    case = (await smart.http.post(f"/api/drafts/{draft}/approve", json={})).json()["case_id"]
    again = await smart.run(b, [case], ai_mode="off")
    assert again["cases"][0]["verdict"] == "PASS", again["attempts"][case][0]["reason"]
    # The same way on a build where the right answer no longer opens the door is a real failure or a block, never a pass.
    assert (await smart.http.post(f"/api/drafts/{draft}/approve", json={})).status_code == 400


async def test_learning_leaves_knowledge_and_sound_drafts(smart):
    smart.script(
        play=["Right", "Wrong", "Confirm", "done"],
        about={"about": "Một cánh cửa", "loop": "Chọn rồi xác nhận", "screens": [], "risks": []},
        lessons={"lessons": ["Phải chọn Right trước khi bấm Confirm"]},
        cases={"cases": [DOOR]},
    )
    import copy

    from reproowl.core import profile

    real = profile.built_in

    def quick():
        cases = copy.deepcopy(real())
        cases["AI-LEARN"].steps = [{"play": {"learn": True, "goal": "look around", "moves": 4}}]
        return cases

    profile.built_in = quick
    try:
        r = await smart.run(smart.build("b1"), mode="learn", ai_mode="auto")
    finally:
        profile.built_in = real
    assert r["cases"][0]["verdict"] == "PASS"
    k = (await smart.http.get("/api/knowledge", params={"project": "toy"})).json()
    assert k["known"]["about"] == "Một cánh cửa" and k["lessons"][0]["text"].startswith("Phải chọn")
    assert (
        k["drafts"][0]["data"]["expect"] == ["door.open == true"] and len(k["drafts"][0]["data"]["dropped_lines"]) == 2
    )
    case = (await smart.http.post(f"/api/drafts/{k['drafts'][0]['id']}/approve", json={"severity": "P0"})).json()[
        "case_id"
    ]
    rules = yaml.safe_load((paths.games() / "toy/rules.yaml").read_text())
    assert rules["A-R01"]["approval"] == "approved" and rules["A-R01"]["severity"] == "P0" and case == "A01"
    smart.script(play=["Right", "Confirm"])
    assert (await smart.run("b1", [case], ai_mode="auto"))["cases"][0]["verdict"] == "PASS"
    assert (await smart.run("b1", [case], ai_mode="off"))["cases"][0]["verdict"] == "BLOCKED"


async def test_a_failure_gets_one_guess_and_keeps_its_verdict(smart):
    smart.script(
        causes={
            "summary": "Cửa mở sai",
            "causes": [{"what": "thiếu kiểm tra", "because": "door.open đổi", "file": "", "confidence": "low"}],
            "next": [],
        }
    )
    await smart.run(smart.build("b1", "wrong_ok"), ["T02"], ai_mode="auto", limits={"reproduce_attempts": 1})
    for _ in range(60):
        i = (await smart.http.get("/api/issues")).json()
        if i and i[0]["ai"]:
            break
        import asyncio

        await asyncio.sleep(0.05)
    assert i[0]["ai"]["summary"] == "Cửa mở sai" and i[0]["verdict"] == "FAIL" and i[0]["reproduced"] == 1
    assert "phỏng đoán" in (await smart.http.get(f"/api/issues/{i[0]['id']}/ticket")).text


async def test_a_request_becomes_a_plan_of_cases_that_exist(smart):
    smart.build("b1")
    smart.script(
        kind={"kind": "run_cases", "cases": ["T01", "T01"], "goal": "", "reached_when": [], "say": "Chạy ca mở cửa"}
    )
    a = (await smart.http.post("/api/ask", json={"project_id": "toy", "wish": "kiểm tra cửa"})).json()
    assert a["kind"] == "run_cases" and a["cases"] == ["T01"] and a["build"] == "b1"
    smart.script(kind="broken")
    r = await smart.http.post("/api/ask", json={"project_id": "toy", "wish": "kiểm tra cửa"})
    assert r.status_code == 400 and "no answer" in r.json()["detail"]


async def test_without_a_model_ordinary_cases_still_run(smart):
    (paths.home() / "no_model").touch()
    b = smart.build("b1")
    assert (await smart.run(b, ["T01"], ai_mode="auto"))["cases"][0]["verdict"] == "PASS"
    r = await smart.http.post("/api/runs", json={"project_id": "toy", "build_id": b, "mode": "goal", "goal": "mở cửa"})
    assert r.status_code == 400 and "AI" in r.json()["detail"]


def test_answers_are_checked_against_what_was_asked():
    schema = mind.obj(pick={"type": "integer", "enum": [0, 1]}, items={**mind.LIST(mind.TEXT(5), 2), "minItems": 1})
    assert mind._shape({"pick": 1, "items": ["a"]}, schema) == ""
    for bad in (
        {"pick": 2, "items": ["a"]},
        {"pick": 1, "items": []},
        {"pick": 1},
        {"pick": True, "items": ["a"]},
        {"pick": 1, "items": [3]},
        [],
        "x",
    ):
        assert mind._shape(bad, schema), bad


def test_an_older_database_is_brought_up_to_date(tmp_path):
    old = tmp_path / "old.db"
    store.Store(old).db.close()
    db = sqlite3.connect(old)
    db.execute("alter table runs drop column goal")
    db.execute("alter table issues drop column ai")
    db.commit()
    db.close()
    s = store.Store(old)
    assert s.all("select goal from runs") == [] and s.all("select ai from issues") == []


async def test_leaving_by_the_back_key_is_not_a_crash(smart):
    smart.script(play=["Escape", "Right", "Confirm"])
    r = await goal(smart, smart.build("b1", "back_leaves"))
    a = r["attempts"]["AI-GOAL"]
    assert r["cases"][0]["verdict"] == "PASS" and len(a) == 1 and a[0]["data"]["launches"] == 2


async def test_an_eye_that_is_not_trusted_reports_nothing():
    class Blurry(ai.Mock):
        sharp = False

    assert await mind.Mind(None, Blurry()).inspect("x.png") == []


async def test_a_rule_said_before_is_not_proposed_again(smart):
    smart.script(
        play=["Right", "Confirm"],
        cases={
            "cases": [
                DOOR,
                {**DOOR, "title": "Tên khác"},
                {
                    **DOOR,
                    "rule": "Cửa đã mở thì đứng yên",
                    "expect": DOOR["reached_when"],
                },  # checks nothing beyond having got there
                {**DOOR, "rule": "door.open == true"},
            ]
        },
    )  # an expression is not a rule anyone can approve
    await goal(smart, smart.build("b1"))
    made = [
        (await smart.http.post("/api/write", json={"project_id": "toy", "wish": "viết ca"})).json()["drafts"]
        for _ in range(2)
    ]
    assert [len(m) for m in made] == [1, 0]


async def test_back_in_the_same_state_it_must_try_something_else(smart):
    smart.script(play=["Left"])  # a player who would press the same thing for ever
    r = await goal(smart, smart.build("b1"), limits={"wall_minutes": 0.3})
    asked = (paths.home() / "asked.txt").read_text()
    assert "(not tried in this state)" in asked
    assert r["attempts"]["AI-GOAL"][0]["data"]["ai"]["played"][0]["moves"] > 3


async def test_a_step_is_not_taken_straight_back_twice(smart):
    smart.script(
        play=["Right", "Wrong"] * 20
    )  # up, down, up, down: stays near 0 unless the way back is closed, then it has to go where it has not been
    r = await goal(smart, smart.build("b1", fault="dial"), until=("level <= -4",), limits={"wall_minutes": 0.5})
    assert r["cases"][0]["verdict"] == "PASS"


async def test_getting_nowhere_brings_one_piece_of_advice(smart):
    smart.script(play=["Right", "Wrong"] * 40, advice={"advice": "Bấm Confirm sau khi chọn Right"})
    await goal(smart, smart.build("b1", fault="dial"), until=("level == 99",), limits={"wall_minutes": 0.5})
    asked = (paths.home() / "asked.txt").read_text()
    assert "ADVICE FROM A SENIOR TESTER: Bấm Confirm sau khi chọn Right" in asked
