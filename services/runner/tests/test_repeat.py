"""A problem played again: counted, shortened, filmed, and told to whoever fixes it."""

import json

from PIL import Image
from reproowl import paths
from reproowl.play import repeat
from test_ai import smart  # noqa: F401
from test_live import begin, game

T = lambda b: {"tap": {"ui": b}}


async def test_a_detour_is_left_out_and_a_press_keeps_its_waiting():
    path = [T("A"), {"pause": 2}, T("B"), T("C"), T("D")]
    tried = []

    async def shows(way):
        tried.append(way)
        names = [s["tap"]["ui"] for s in way if "tap" in s]
        return ["x"] * (len(way) + 1) if {"A", "D"} <= set(names) else None

    short = await repeat.shorten(path, ["home", "one", "one", "two", "one", "end"], shows)
    assert short == [T("A"), {"pause": 2}, T("D")] and tried[0] == short  # back on the same screen: the loop goes first
    assert len(tried) <= repeat.SHORTER
    start = {"start": {"save": "r1/x/start-1"}}
    assert all(w[0] == start for w in repeat.shorter([start, T("A"), T("B")], ["m", "m", "n", "o"]))


async def test_a_problem_is_counted_shortened_filmed_and_written_into_the_ticket(service):
    name = game(service, "rpg", "format")
    await service.finish(begin(service, name, 14))
    id_ = service.store.one("select id from issues where project=?", name)["id"]
    recipe = json.loads(service.store.one("select recipe from issues where id=?", id_)["recipe"])
    service.store.update(
        "issues",
        id_,
        recipe={
            **recipe,
            "path": [T("Shop"), T("Leave"), T("Bag"), T("Leave"), T("Shop"), T("Leave"), T("Bag")],
            "place": None,
        },
    )
    begun = (await service.http.post(f"/api/issues/{id_}/reproduce", json={"attempts": 3})).json()
    assert "run_id" in begun, begun
    r = await service.finish(begun["run_id"], 120)
    i = (await service.http.get(f"/api/issues/{id_}")).json()
    assert r["status"] == "COMPLETED" and (i["reproduced"], i["tried"], i["status"]) == (3, 3, "open"), (
        r["reason"],
        i["repro"],
        i["log"],
    )
    assert i["repro"]["was"] == 7 and i["recipe"]["path"] in ([T("Bag")], [T("Shop")]) and not i["retests"], i["repro"]
    assert "3/3" in i["log"][-1]["what"] and "từ 7 còn 1 bước" in i["log"][-1]["what"]
    ticket = (await service.http.get(f"/api/issues/{id_}/ticket")).text
    assert r["advice"] == "Bị 3/3 lần, rút từ 7 còn 1 bước."
    assert "bị 3/3 lần" in ticket and "Các bước: bấm" in ticket
    service.store.update("builds", name, fault="")
    await service.finish(
        (await service.http.post(f"/api/issues/{id_}/reproduce", json={"attempts": 2})).json()["run_id"], 60
    )
    i = (await service.http.get(f"/api/issues/{id_}")).json()
    assert (i["reproduced"], i["tried"], i["status"]) == (0, 2, "open")  # not coming back is not the same as fixed


async def test_a_crash_is_reproduced_and_what_came_after_is_not_part_of_the_way(service):
    name = game(service, "crashy")
    await service.finish(begin(service, name, 12))
    id_ = service.store.one("select id from issues where project=?", name)["id"]
    recipe = json.loads(service.store.one("select recipe from issues where id=?", id_)["recipe"])
    service.store.update("issues", id_, recipe={**recipe, "path": [T("Help"), T("Help"), T("Map"), T("Help")]})
    await service.finish(
        (await service.http.post(f"/api/issues/{id_}/reproduce", json={"attempts": 2})).json()["run_id"], 90
    )
    i = (await service.http.get(f"/api/issues/{id_}")).json()
    assert (i["reproduced"], i["tried"]) == (2, 2) and i["recipe"]["path"] == [T("Map")], i["repro"]


async def test_new_problems_are_played_again_after_a_test_and_a_place_never_reached_is_not_counted(service):
    name = game(service, "rpg", "format")
    await service.finish(begin(service, name, 14, repeat=True))
    runs = service.store.all("select id, mode, goal from runs where project=? order by id", name)
    assert [r["mode"] for r in runs] == ["test", "recheck"] and json.loads(runs[1]["goal"])["times"] == repeat.TIMES
    await service.finish(f"r{runs[1]['id']}", 90)
    id_ = service.store.one("select id from issues where project=?", name)["id"]
    recipe = json.loads(service.store.one("select recipe from issues where id=?", id_)["recipe"])
    service.store.update(
        "issues", id_, repro="", recipe={**recipe, "path": [T("Nowhere")], "place": "Nowhere"}, reproduced=0, tried=0
    )
    await service.finish((await service.http.post(f"/api/issues/{id_}/reproduce", json={})).json()["run_id"], 90)
    i = (await service.http.get(f"/api/issues/{id_}")).json()
    assert i["tried"] == 0 and i["repro"] is None and "chưa tới lại được" in i["log"][-1]["what"]


async def test_a_way_met_in_the_middle_of_a_game_begins_on_its_own_save(service):
    name = game(service, "rpg", "format")
    await service.finish(begin(service, name, 14))
    id_ = service.store.one("select id from issues where project=?", name)["id"]
    recipe = json.loads(service.store.one("select recipe from issues where id=?", id_)["recipe"])
    kept = paths.evidence() / "r1" / "kept" / "start-2"
    kept.mkdir(parents=True)
    (kept / "save.json").write_text(json.dumps({"gold": 777, "potions": 3}))
    service.store.update("issues", id_, recipe={**recipe, "path": [{"start": {"save": "r1/kept/start-2"}}, T("Bag")]})
    await service.finish(
        (await service.http.post(f"/api/issues/{id_}/reproduce", json={"attempts": 1})).json()["run_id"], 60
    )
    seen = json.loads(
        service.store.one("select data from attempts where case_id='AI-RECHECK' order by id limit 1")["data"]
    )["facts"]
    assert "777" in json.dumps(seen), seen
    assert str(kept) in (await service.http.get(f"/api/issues/{id_}/ticket")).text


async def test_the_clip_of_a_real_run_is_kept_and_can_be_opened(service):
    name = game(service, "world", "black")
    await service.finish(begin(service, name, 8, checks=["ui", "look"]), 60)
    id_ = service.store.one("select id from issues where project=? and recipe like '%blank%'", name)["id"]
    await service.finish(
        (await service.http.post(f"/api/issues/{id_}/reproduce", json={"attempts": 2})).json()["run_id"], 120
    )
    i = (await service.http.get(f"/api/issues/{id_}")).json()
    assert i["reproduced"] == 2 and i["repro"]["clip"], (i["repro"], i["log"])
    got = await service.http.get(f"/files/{i['repro']['clip']}")
    assert got.status_code == 200 and got.content[:6] == b"GIF89a"
    assert "Clip: " in (await service.http.get(f"/api/issues/{id_}/ticket")).text


def test_the_picture_shows_the_step_and_where_it_was_pressed(tmp_path):
    import io

    reel, frames = repeat.Reel.__new__(repeat.Reel), []
    for k in range(5):
        b = io.BytesIO()
        Image.new("RGB", (900, 500), (40 * k, 90, 60)).save(b, "JPEG")
        frames.append((k * 0.4, b.getvalue(), f"{k}/5  bấm Cửa hàng", (0.5, 0.5) if k == 2 else None))
    reel.frames = [*frames, (2.1, b"half", "", None)]
    assert reel._write(tmp_path / "clip.gif")
    with Image.open(tmp_path / "clip.gif") as g:
        assert g.n_frames == 5 and g.size == (540, 330)
