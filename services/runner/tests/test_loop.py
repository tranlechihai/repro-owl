"""The whole way round: Claude fixes or disagrees, the game is played again, and what is still broken goes back."""

import asyncio
import json
import subprocess
import sys
import time

import pytest
from reproowl.scheduler import coder, keep_before, loop
from reproowl.targets.editors import Editor
from test_ai import brain, smart  # noqa: F401
from test_editor import Unity, look_for, problems

# Stands in for `claude -p`: asks the hook before each write as Claude Code does, and answers what the test wrote down.
CLAUDE = """#!/usr/bin/env python3
import json, pathlib, subprocess, sys
home, args = pathlib.Path(__file__).parent, sys.argv[1:]
after = lambda name: args[args.index(name) + 1] if name in args else None
plan = json.loads((home / "plan.json").read_text())
step = plan.pop(0)
(home / "plan.json").write_text(json.dumps(plan))
with (home / "asked.jsonl").open("a") as f:
    f.write(json.dumps({{"text": sys.stdin.read(), "resume": after("--resume"), "session": after("--session-id"), "args": args}}) + "\\n")
if step.get("sleep"):
    import time; time.sleep(step["sleep"])
hook = json.loads(after("--settings"))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
refused = []
for name, text in step.get("write", {{}}).items():
    asked = json.dumps({{"tool_input": {{"file_path": str(pathlib.Path.cwd() / name)}}}})
    got = subprocess.run(hook, shell=True, input=asked, text=True, capture_output=True)
    if got.returncode:
        refused.append(got.stderr)
    else:
        pathlib.Path(name).write_text(text)
(home / "refused.json").write_text(json.dumps(refused))
answer = {{"cause": "faults:1", "outcome": step.get("outcome", "fixed"), "says": step.get("says", "đã sửa")}}
print(json.dumps({{"is_error": "error" in step, "result": step.get("error", ""), "subtype": "success", "structured_output": answer, "total_cost_usd": 0.1}}))
"""


@pytest.fixture
def claude(home, monkeypatch):
    file = home / "claude-code"
    file.write_text(CLAUDE.format())
    file.chmod(0o755)
    monkeypatch.setattr(loop, "LOOK", 0.05)
    monkeypatch.setattr(loop, "SETTLE", 0.2)
    monkeypatch.setattr(loop, "RELOAD", 1)

    class Said:
        def plan(self, *steps):
            (home / "plan.json").write_text(json.dumps(steps))

        def asked(self):
            f = home / "asked.jsonl"
            return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

        def refused(self):
            return json.loads((home / "refused.json").read_text())

    return Said()


@pytest.fixture
async def broken(smart, claude, home):  # noqa: F811
    """A Unity project with one broken model, found by a scan, which takes no time."""
    toy, folder = home / "games/toy/profile.yaml", home / "Toy"
    (folder / "Assets").mkdir(parents=True)
    toy.write_text(
        toy.read_text().replace("share_media: false", "share_media: true") + f"source: {{path: '{folder}'}}\n"
    )
    async with Unity(smart, folder, can=["refresh"]) as unity:
        unity.faults.write_text("model")
        await look_for(smart, models=True)
        smart.unity, smart.id = unity, (await problems(smart))["model"]["id"]
        yield smart


async def give(s, **more):
    r = await s.http.post("/api/loop", json={"ids": [s.id], **more})
    assert r.status_code == 200, r.text


async def turn(s, do, **more):
    r = await s.http.post(f"/api/issues/{s.id}/loop", json={"do": do, **more})
    assert r.status_code == 200, r.text
    return r.json()


async def comes_to(s, *stages, seconds=40):
    for _ in range(int(seconds / 0.05)):
        i = (await s.http.get(f"/api/issues/{s.id}")).json()
        if i["loop"]["stage"] in stages:
            return i
        await asyncio.sleep(0.05)
    raise AssertionError((i["loop"], i["log"][-3:]))


async def test_a_wrong_fix_comes_back_and_the_right_one_ends_it(broken, claude):
    claude.plan(
        {"write": {"faults": "model "}, "says": "thử lần một"}, {"write": {"faults": ""}, "says": "neo lại nút"}
    )
    await give(broken, note="nút Confirm")
    i = await comes_to(broken, "gone", "yours")
    assert i["loop"]["stage"] == "gone" and i["status"] == "not_seen" and i["loop"]["round"] == 2, i["loop"]
    first, second = claude.asked()
    assert broken.id in first["text"] and "nút Confirm" in first["text"]
    assert "still there" in second["text"] and second["resume"] == first["session"]
    assert broken.unity.refreshed == 2  # Unity was told to read the new code each time
    assert i["loop"]["files"] == ["faults"] and "-model" in i["loop"]["diff"]


async def test_claude_may_disagree_and_the_developer_decides(broken, claude):
    claude.plan({"outcome": "not_a_bug", "says": "cố ý"}, {"write": {"faults": ""}})
    await give(broken)
    i = await comes_to(broken, "objected")
    assert i["loop"]["asking"] and i["loop"]["said"] == "cố ý" and i["status"] == "sent" and not i["retests"]
    await turn(broken, "insist", note="nút phải nhìn thấy đủ")
    i = await comes_to(broken, "gone")
    assert "wants this fixed" in claude.asked()[1]["text"] and "nhìn thấy đủ" in claude.asked()[1]["text"]

    claude.plan({"outcome": "not_a_bug", "says": "cố ý"})
    await give(broken)
    await comes_to(broken, "objected")
    assert (await turn(broken, "agree"))["status"] == "closed"


async def test_after_three_rounds_a_person_is_asked_and_can_take_it_all_back(broken, claude):
    claude.plan(*({"write": {"faults": "model" + " " * n, "Assets/New.cs": "x"}} for n in (1, 2, 3)))
    await give(broken)
    i = await comes_to(broken, "yours", "gone")
    assert "3 vòng" in i["loop"]["says"] and i["status"] == "open" and len(claude.asked()) == 3
    folder = broken.unity.folder
    (folder / "Assets/New.cs").write_text("mine now")
    r = await broken.http.post(f"/api/issues/{broken.id}/loop", json={"do": "undo"})
    assert r.status_code == 400 and "New.cs" in r.json()["detail"] and broken.unity.faults.read_text() == "model   "
    (folder / "Assets/New.cs").write_text("x")
    await turn(broken, "undo")
    assert broken.unity.faults.read_text() == "model" and not (folder / "Assets/New.cs").exists()


async def test_code_that_does_not_compile_goes_back_without_being_played(broken, claude):
    broken.unity.broken = ["faults(1,1): error CS1002: ; expected", ""]
    claude.plan({"write": {"faults": "x"}}, {"write": {"faults": ""}})
    plays = broken.unity.scans
    await give(broken)
    i = await comes_to(broken, "gone", "yours")
    assert i["loop"]["stage"] == "gone" and "CS1002" in claude.asked()[1]["text"] and broken.unity.scans == plays + 1


async def test_new_scripts_are_not_played_before_unity_has_them(broken, claude, monkeypatch):
    monkeypatch.setattr(loop, "RELOAD", 60)
    claude.plan({"write": {"faults": "", "Assets/Button.cs": "x"}})
    await give(broken)
    for _ in range(200):
        if broken.unity.refreshed:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(1)
    i = (await broken.http.get(f"/api/issues/{broken.id}")).json()
    assert i["loop"]["stage"] == "ready" and "nạp code mới" in i["loop"]["says"]  # it still calls itself ready
    next(iter(Editor.open.values())).since = time.time()  # and comes back with the new scripts
    assert (await comes_to(broken, "gone", "yours"))["loop"]["stage"] == "gone"


async def test_said_to_be_fixed_without_a_change_is_not_believed(broken, claude):
    claude.plan({"outcome": "fixed"})
    await give(broken)
    assert "không đổi file nào" in (await comes_to(broken, "yours", "retest"))["loop"]["says"]
    claude.plan({"error": "Not logged in"})
    await give(broken)
    assert "Not logged in" in (await comes_to(broken, "yours"))["loop"]["says"]


async def test_scenes_and_other_folders_are_refused(broken, claude):
    claude.plan(
        {"write": {"Assets/Main.unity": "x", "../outside.txt": "x", ".git/config": "x"}, "outcome": "needs_you"}
    )
    await give(broken)
    await comes_to(broken, "yours")
    assert len(claude.refused()) == 3 and not (broken.unity.folder.parent / "outside.txt").exists()


async def test_it_waits_for_another_claude_and_can_be_stopped(broken, claude, monkeypatch):
    monkeypatch.setattr(loop.auto, "coder", lambda *a: 5)
    claude.plan({"sleep": 30})
    await give(broken)
    for _ in range(100):
        i = (await broken.http.get(f"/api/issues/{broken.id}")).json()
        if i["loop"]["says"]:
            break
        await asyncio.sleep(0.05)
    assert "phiên Claude khác" in i["loop"]["says"] and not claude.asked()
    monkeypatch.setattr(loop.auto, "coder", lambda *a: 999)
    await comes_to(broken, "claude")
    assert (await turn(broken, "stop"))["loop"]["stage"] == "stopped"
    await asyncio.sleep(0.3)
    assert (await broken.http.get(f"/api/issues/{broken.id}")).json()["status"] == "open"


async def test_a_disagreement_from_vs_code_is_shown_too(broken):
    r = await broken.http.post(
        f"/mcp-api/problem/{broken.id}/disagree", json={"kind": "not_worth_it", "reason": "hiếm gặp"}
    )
    assert r.status_code == 200
    i = (await broken.http.get(f"/api/issues/{broken.id}")).json()
    assert i["loop"]["stage"] == "objected" and i["loop"]["said"] == "hiếm gặp"


async def test_a_game_without_its_code_asks_for_the_folder(smart, claude, home):  # noqa: F811
    smart.build("b1", "wrong_ok")
    await smart.run("b1")
    issue = (await smart.http.get("/api/issues")).json()
    assert issue, "the toy build has a fault"
    smart.id = issue[0]["id"]
    toy = home / "games/toy/profile.yaml"
    toy.write_text(toy.read_text().replace('report_sharing: "summary"', 'report_sharing: "full"'))
    r = await smart.http.post("/api/loop", json={"ids": [smart.id]})
    assert r.status_code == 400 and "thư mục code" in r.json()["detail"]
    (home / "code/toy").mkdir(parents=True)
    r = await smart.http.post("/api/source", json={"project_id": "toy", "path": str(home / "code/toy")})
    assert r.status_code == 200, r.text
    claude.plan({"write": {"door.c": "fixed"}}, {"outcome": "needs_you", "says": "bản build cũ"})
    await give(smart)
    i = await comes_to(smart, "ready")
    for _ in range(100):
        i = (await smart.http.get(f"/api/issues/{smart.id}")).json()
        if "bản build mới" in i["loop"]["says"]:
            break
        await asyncio.sleep(0.05)
    old = smart.store.one("select * from builds where id='b1'")
    smart.store.insert("builds", **{**old, "id": "b2", "created": "2998"})
    assert (await comes_to(smart, "gone", "yours"))["loop"][
        "said"
    ] == "bản build cũ"  # still broken: made before the fix
    smart.store.insert("builds", **{**old, "id": "b3", "fault": "", "created": "2999"})
    assert (await comes_to(smart, "gone"))["loop"]["run"] and len(claude.asked()) == 2
    claude.plan({"outcome": "needs_you", "says": "code đã đúng, chỉ cần build lại"})
    await give(smart)
    i = await comes_to(smart, "gone")  # a newer build is there already: it is played without asking anyone
    assert i["loop"]["files"] == [] and i["retests"][-1]["build"] == "b3" and len(claude.asked()) == 3


def test_the_first_state_of_a_file_is_the_one_that_is_kept(tmp_path):
    game, kept = tmp_path / "game", tmp_path / "kept"
    game.mkdir()
    (game / "a.cs").write_text("one")
    for text in ("two", "three"):
        subprocess.run(
            [sys.executable, keep_before.__file__, str(kept), str(game)],
            input=json.dumps({"tool_input": {"file_path": str(game / "a.cs")}}),
            text=True,
            check=True,
        )
        (game / "a.cs").write_text(text)
    assert (kept / "a.cs").read_text() == "one" and coder.changed(game, kept) == ["a.cs"]
