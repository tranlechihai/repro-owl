"""The open Unity Editor as the place to test, with a stand-in for the Editor and the toy game played inside it."""

import asyncio
import json
import os
import subprocess
import sys

import pytest
import websockets
from conftest import FIX
from reproowl.targets import editors
from test_ai import brain, smart  # noqa: F401


class Unity:
    """Behaves like OwlEditor.cs: one line to the service, Play on request, a scan of the models."""

    def __init__(self, service, folder, **hello):
        self.service, self.folder, self.hello = service, folder, hello
        self.game, self.opened, self.busy, self.faults, self.plays = None, [], "", folder / "faults", 0
        self.scanned, self.scans, self.refreshed, self.broken = None, 0, 0, []

    async def __aenter__(self):
        self.socket = await websockets.connect(f"ws://127.0.0.1:{self.service.port}/editor")
        await self.say(
            "hello",
            path=str(self.folder),
            title="Toy",
            unity="6000.3",
            pid=1,
            devices=["Tall", "Small"],
            portrait=True,
            **self.hello,
        )
        self.project = json.loads(await self.socket.recv())["project"]
        await self.state("ready")
        self.task = asyncio.create_task(self.listen())
        return self

    async def __aexit__(self, *_):
        self.task.cancel()
        await self.socket.close()
        if self.game and self.game.poll() is None:
            self.game.kill()

    async def say(self, type_, **body):
        await self.socket.send(json.dumps({"type": type_, **body}))

    async def state(self, name, mine=False):
        await self.say("state", state=name, mine=mine, errors="", scene="Hall")

    async def listen(self):
        async for raw in self.socket:
            m = json.loads(raw)
            if m["type"] == "play":
                if self.busy:
                    await self.say("refused", id=m["id"], why=self.busy)
                    continue
                self.plays += 1
                await self.say("starting", id=m["id"])
                await self.state("playing", True)
                self.game = subprocess.Popen(
                    [sys.executable, str(FIX / "toy_game.py"), *m["args"], "--reproowl-faults", str(self.faults)],
                    env={**os.environ},
                )
                asyncio.create_task(self.ended(self.game))
            elif m["type"] == "scan":
                self.scans += 1
                await self.say("scan_progress", id=m["id"], done=1, total=1, at="Assets/Crate.prefab")
                if self.scanned:  # what the plugin answers from 0.6 on
                    from PIL import Image

                    for v in (v for s in self.scanned.get("shots", []) for v in s["views"]):
                        Image.new("RGB", (64, 64), "gray").save(os.path.join(m["folder"], v))
                    await self.say(
                        "scan_done",
                        id=m["id"],
                        **{
                            "models": 1,
                            "triangles": 12,
                            "looked": 1,
                            "limit": 100,
                            "shots": [],
                            "findings": [],
                            "unseen": [],
                        }
                        | self.scanned,
                    )
                    continue
                bad = "model" in (self.faults.read_text() if self.faults.exists() else "")
                await self.say(
                    "scanned",
                    id=m["id"],
                    models=1,
                    triangles=12,
                    looked=1,
                    limit=100,
                    shots=[],
                    findings=[
                        {
                            "kind": "material",
                            "asset": "Assets/Crate.prefab",
                            "object": "Crate/Lid",
                            "what": "thiếu vật liệu",
                            "severity": "P1",
                        }
                    ]
                    if bad
                    else [],
                )
            elif m["type"] == "open":
                self.opened.append(m)
            elif m["type"] == "refresh":
                self.refreshed += 1
                await self.say("refreshed", id=m["id"])
                if self.broken:
                    await self.say("state", state="ready", mine=False, errors=self.broken.pop(0), scene="Hall")

    async def ended(self, game):
        while game.poll() is None:
            await asyncio.sleep(0.02)
        await self.state("ready")


@pytest.fixture
async def unity(smart, home):  # noqa: F811
    toy = home / "games/toy/profile.yaml"
    folder = home / "Toy"
    (folder / "Assets").mkdir(parents=True)
    toy.write_text(
        toy.read_text().replace("share_media: false", "share_media: true") + f"source: {{path: '{folder}'}}\n"
    )
    async with Unity(smart, folder) as u:
        yield u


async def look_for(s, **more):
    r = await s.http.post("/api/test", json={"minutes": 1, "checks": ["ui", "perf"], "wish": "mở cửa", **more})
    assert r.status_code == 200, r.text
    return await s.finish(r.json()["run_id"], 90)  # a test may use the whole minute it was given


async def problems(s):
    return {i["kind"]: i for i in (await s.http.get("/api/issues")).json()}


MISSION = {
    "missions": {
        "missions": [{"goal": "open the door", "card": "", "until": ["door.open == true"], "right": "", "why": "cửa"}]
    }
}


async def test_a_problem_goes_from_found_to_fixed_to_gone_and_back(smart, unity):  # noqa: F811
    smart.script(play=["Right", "Confirm"], **MISSION)
    unity.faults.write_text("cut throws")
    r = await look_for(smart, devices=["Tall", "Small"])
    assert r["status"] == "COMPLETED", r
    found = await problems(smart)
    assert set(found) == {"ui", "error"}
    assert found["ui"]["spot"]["devices"] == ["Small"] and found["ui"]["verdict"] == "FAIL"
    assert "Door.cs:12" in found["error"]["observed"]["thấy"] and found["error"]["status"] == "open"

    sent = (await smart.http.post("/api/send", json={"ids": [found["ui"]["id"]]})).json()
    assert found["ui"]["id"] in sent["prompt"] and sent["link"].startswith("vscode://anthropic.claude-code/")
    assert (await problems(smart))["ui"]["status"] == "sent"

    async def say_fixed():
        a = (
            await smart.http.post(
                f"/mcp-api/problem/{found['ui']['id']}/fixed",
                json={"note": "neo lại nút", "files": ["Assets/A.prefab"]},
            )
        ).json()
        assert a["retest"], a
        await smart.finish(a["retest"])
        return (await problems(smart))["ui"]

    assert (await say_fixed())["status"] == "open"  # said to be fixed, and it was not
    unity.faults.write_text("throws")
    i = await say_fixed()
    assert i["status"] == "not_seen" and i["retests"][-1]["outcome"] == "not_seen"
    assert [l["who"] for l in i["log"]].count("claude") == 2

    unity.faults.write_text("cut throws")
    smart.script(play=["Right", "Confirm"], **MISSION)
    await look_for(smart, devices=["Tall", "Small"])
    i = (await problems(smart))["ui"]
    assert i["status"] == "open" and any("quay lại" in l["what"] for l in i["log"])


async def test_a_developer_who_is_playing_is_not_disturbed(smart, unity):  # noqa: F811
    unity.busy = "Bạn đang Play trong Editor"
    r = await look_for(smart)
    assert r["status"] == "ERROR" and "đang Play" in r["reason"] and unity.plays == 0


async def test_models_are_scanned_without_playing_and_retested_alone(smart, unity):  # noqa: F811
    unity.faults.write_text("model")
    r = await look_for(smart, models=True)
    i = (await problems(smart))["model"]
    assert r["status"] == "COMPLETED" and i["spot"]["asset"] == "Assets/Crate.prefab" and unity.plays == 0
    unity.faults.write_text("")
    back = (await smart.http.post(f"/api/issues/{i['id']}/retest", json={})).json()
    await smart.finish(back["run_id"])
    assert (await problems(smart))["model"]["status"] == "not_seen"
    await smart.http.post(f"/api/issues/{i['id']}/show")
    await asyncio.sleep(0.1)
    assert unity.opened[0]["asset"] == "Assets/Crate.prefab"


def shot(asset, size, placed=None):
    return {
        "asset": asset,
        "file": "model-00-1.jpg",
        "views": [f"model-00-{n}.jpg" for n in (1, 2, 3, 4)],
        "size": size,
        "placed": placed,
    }


async def test_a_chair_as_tall_as_a_house_is_told_and_measured_again(smart, unity):  # noqa: F811
    smart.script(
        play=["Left"],
        known={"thing": "Ghế", "known": True, "smallest": 80, "largest": 120},
        suspect={"thing": "Ghế", "parts": "", "suspect": "none"},
    )
    unity.scanned = {"shots": [shot("Assets/Chair.prefab", [0.6, 0.9, 0.6], [1, 7])]}
    r = await look_for(smart, models=True)
    i = (await problems(smart))["model"]
    assert (
        r["status"] == "COMPLETED"
        and i["title"] == "Cỡ không giống thật: Chair.prefab"
        and "Ghế dài 6,3 m, ngoài đời khoảng 80 cm tới 1,2 m" in i["observed"].values()
        and len(i["spot"]["views"]) == 4
        and i["verdict"] == "REVIEW"
    ), i

    async def again():
        await smart.finish((await smart.http.post(f"/api/issues/{i['id']}/retest", json={})).json()["run_id"])
        return (await problems(smart))["model"]

    unity.scanned = {
        "shots": [shot("Assets/Chair.prefab", [0.6, 0.9, 0.6])]
    }  # the scene it stood in is closed: nothing can be said
    assert (await again())["status"] == "open"
    unity.scanned = {"shots": [shot("Assets/Chair.prefab", [0.6, 0.9, 0.6], [1, 1])]}
    assert (await again())["status"] == "not_seen"


async def test_what_could_not_be_opened_is_not_called_fixed(smart, unity):  # noqa: F811
    unity.scanned = {
        "findings": [
            {
                "kind": "scale",
                "asset": "Assets/Hall.unity",
                "from": "Assets/Hall.unity",
                "object": "Lamp",
                "what": "scale bằng 0",
                "severity": "P2",
            }
        ]
    }
    await look_for(smart, models=True)
    i = (await problems(smart))["model"]
    for scanned, status in (({"unseen": ["Assets/Hall.unity"]}, "open"), ({"unseen": []}, "not_seen")):
        unity.scanned = scanned
        await smart.finish((await smart.http.post(f"/api/issues/{i['id']}/retest", json={})).json()["run_id"])
        assert (await problems(smart))["model"]["status"] == status


async def test_a_broken_looking_model_is_looked_at_again_by_the_ai(smart, unity):  # noqa: F811
    from reproowl.core import findings

    said = {
        "play": ["Left"],
        "known": {"thing": "Thùng", "known": False, "smallest": 0, "largest": 0},
        "suspect": {"thing": "Thùng", "parts": "nắp, thân", "suspect": "Nắp bị thủng"},
    }
    judged = lambda fault: {
        "there": "lỗ",
        "usual": "Nắp phải kín",
        "fault": fault,
        "where": "Nắp",
        "what": "Nắp bị thủng",
    }
    smart.script(**said, there=judged("torn"))
    unity.scanned = {"shots": [shot("Assets/Box.fbx", [1, 1, 1])]}
    await look_for(smart, models=True)
    i = (await problems(smart))["look"]
    assert i["title"] == "Model mất một mảng bề mặt: Box.fbx" and i["expected"]["cần"] == "Nắp phải kín"
    for fault, status in (("torn", "open"), ("fine", "not_seen")):
        smart.script(**said, there=judged(fault))
        await smart.finish((await smart.http.post(f"/api/issues/{i['id']}/retest", json={})).json()["run_id"])
        assert (await problems(smart))["look"]["status"] == status
    assert (
        findings.of_size(shot("Assets/Box.fbx", [9, 9, 9]), {"thing": "Thùng", "from": 0.2, "to": 1}) is None
    )  # a bare model nobody placed


async def test_a_build_runs_beside_the_editor_and_two_builds_beside_each_other(smart, unity):  # noqa: F811
    smart.script(play=["Left"], **MISSION)
    a = (await smart.http.post("/api/test", json={"project_id": "toy", "wish": "x", "minutes": 1})).json()["run_id"]
    b, c = [await smart.start(smart.build(n, "hang"), ["T01"]) for n in ("b1", "b2")]
    for _ in range(200):
        live = (await smart.http.get("/api/live")).json()
        if len(live) == 3 and all(x["status"] == "RUNNING" for x in live):
            break
        await asyncio.sleep(0.05)
    assert {x["run_id"] for x in live} == {a, b, c} and sum(x["editor"] for x in live) == 1
    for n in (a, b, c):
        await smart.http.post(f"/api/runs/{n}/stop", json={})
    assert {(await smart.finish(n))["status"] for n in (a, b, c)} == {"CANCELLED"}


async def test_an_editor_with_an_unknown_game_brings_it_in(smart, home):  # noqa: F811
    folder = home / "Fresh Game"
    for d in ("Assets", "ProjectSettings", "Packages"):
        (folder / d).mkdir(parents=True)
    (folder / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.3.27f1\n")
    (folder / "ProjectSettings/ProjectSettings.asset").write_text("  productName: Fresh\n")
    (folder / "Packages/manifest.json").write_text('{"dependencies": {}}')
    async with Unity(smart, folder) as u:
        assert u.project not in ("toy", "") and u.project in editors.Editor.open
        assert (await smart.http.get("/mcp-api/projects", params={"folder": str(folder / "Assets")})).json()[
            "here"
        ] == u.project


async def test_a_web_page_cannot_pose_as_the_editor(smart):  # noqa: F811
    with pytest.raises(Exception):
        async with websockets.connect(f"ws://127.0.0.1:{smart.port}/editor", origin="http://evil.example") as w:
            await w.send("{}")
            await w.recv()


def test_slow_frames_and_garbage_are_laid_at_the_games_own_door():
    from reproowl.core.findings import of_perf

    update = (
        "PlayerLoop/Update.ScriptRunBehaviourUpdate/BehaviourUpdate/Assembly-CSharp.dll!Shop::Card.Update() [Invoke]"
    )
    perf = [
        {
            "slow": [
                {"ms": 130, "calls": [{"name": "Card.Update()", "path": update, "ms": 90}]},
                {"ms": 200, "calls": [{"name": "Wide", "path": "Wide", "ms": 9}]},
            ],
            "gc_bytes": 900_000,
            "garbage": [{"path": update, "bytes": 40_000}, {"path": "PlayerLoop/x", "bytes": 100}],
        }
    ]
    found = of_perf(perf, True, [], "")
    assert {(f["recipe"]["check"], f["recipe"]["call"]) for f in found} == {
        ("slow", "Card.Update()"),
        ("garbage", "Card.Update()"),
    }
    assert not of_perf(
        [{"slow": [], "gc_bytes": 900_000}], True, [], ""
    )  # a total that holds ReproOwl's own share accuses nobody
