"""One open game, several things going on in it at once: walking, a second camera, AI eyes. Each planted fault, and a clean place beside it."""

import asyncio

import pytest
from test_ai import brain, smart  # noqa: F401
from test_live import begin, game

MISSION = {"card": "", "goal": "Đi quanh kho", "until": [], "right": "", "why": ""}


async def shown(s, bug, ai=False, **more):
    r = await s.finish(
        begin(
            s,
            game(s, "depot", bug, **({"ai": True} if ai else {})),
            **{"seconds": 14, "checks": ["ui", "look"], **more},
        ),
        90,
    )
    return r | {"found": [(await s.http.get(f"/api/issues/{f['id']}")).json() for f in r["found"]]}


async def test_the_level_is_walked_and_looked_at_everywhere_and_a_clean_one_says_nothing(service):
    r = await shown(service, "")
    data = r["attempts"]["AI-TEST"][0]["data"]
    level = data["levels"][0]
    assert (
        r["found"] == []
        and level["spots"] == level["seen"] == 4
        and level["walked"] == 10
        and data["shots"] == 24
        and len(data["around"]) == 4
    )
    assert all(m[2] == 1 for m in level["map"])


async def test_a_thing_in_the_air_is_one_problem_shown_from_the_nearest_spot_and_checked_again_without_walking(service):
    r = await shown(service, "float")
    assert len(r["found"]) == 1 and "Box" in r["found"][0]["title"]
    f = r["found"][0]
    assert f["spot"]["distance"] == 5.0 and f["picture"].endswith("ghost-004-2.jpg")
    await service.finish((await service.http.post(f"/api/issues/{f['id']}/retest", json={})).json()["run_id"], 60)
    assert (await service.http.get(f"/api/issues/{f['id']}")).json()["retests"][-1]["outcome"] == "still_there"
    service.store.update("builds", "depot-float", fault="")
    await service.finish((await service.http.post(f"/api/issues/{f['id']}/retest", json={})).json()["run_id"], 60)
    assert (await service.http.get(f"/api/issues/{f['id']}")).json()["status"] == "not_seen"


@pytest.mark.parametrize("bug, word", [("fell", "rơi xuyên sàn"), ("pink", "hồng")])
async def test_falling_through_and_missing_shaders_are_found(service, bug, word):
    r = await shown(service, bug)
    assert [f for f in r["found"] if word in f["title"]] and len(r["found"]) == 1, r["found"]


async def test_an_error_of_the_testers_own_plugin_is_never_a_fault_of_the_game(service):
    r = await shown(service, "own")
    assert r["found"] == [] and r["attempts"]["AI-TEST"][0]["data"]["mishaps"] == ["IndexOutOfRangeException: outside"]


async def test_a_player_that_cannot_be_walked_is_no_fault_and_the_camera_still_looks(service):
    r = await shown(service, "stiff")
    level = r["attempts"]["AI-TEST"][0]["data"]["levels"][0]
    assert r["found"] == [] and level["seen"] == 4 and not level["walk"]


async def test_ai_eyes_look_while_the_player_walks_and_what_they_saw_leads_back_there(smart):
    claim, sure = (
        {"thing": "Thùng hàng", "what": "treo giữa không trung", "box": [400, 300, 600, 500]},
        {
            "thing": "Thùng hàng",
            "place": "Giữa kho",
            "usual": "Thùng phải nằm trên kệ",
            "under": "khoảng trống",
            "fault": "in the air",
        },
    )
    smart.script(
        play=["Bag"],
        missions=[MISSION],
        problems={"problems": [claim]},
        usual=sure,
        about={"about": "kho", "loop": "x", "screens": [], "risks": []},
    )
    r = await shown(smart, "", ai=True, seconds=45, checks=["look"])
    data = r["attempts"]["AI-TEST"][0]["data"]
    mine = [f for f in r["found"] if f["expected"].get("cần") == sure["usual"]]
    assert (
        mine and mine[0]["recipe"]["eye"] and mine[0]["recipe"]["look"] in range(6) and mine[0]["verdict"] == "REVIEW"
    )
    assert (
        data["eyes"]["asked"] == data["eyes"]["done"] == 4 and data["unlooked"] == 0 and data["levels"][0]["walked"] > 0
    )


async def test_whoever_watches_sees_each_thing_that_goes_on_the_level_from_above_and_the_newest_pictures(service):
    run, best = begin(service, game(service, "depot", ""), seconds=14, checks=["ui", "look"]), {}
    for _ in range(300):
        live = (await service.http.get("/api/live")).json()
        if live and live[0]["level"] and live[0]["wall"]:
            best = live[0]
            break
        await asyncio.sleep(0.1)
    assert (
        {"player", "ghost", "watch"} <= {x["id"] for x in best["lanes"]}
        and len(best["level"]["map"]) == 10
        and best["level"]["me"]
        and best["level"]["stops"]
    )
    assert (await service.http.get(best["wall"][0])).status_code == 200
    await service.finish(run, 60)
