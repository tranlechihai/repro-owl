"""What the picture shows: every frame, all around a 3D world, and on screens of other shapes. Each fault planted, and a clean room beside it."""

import pytest
from PIL import Image, ImageDraw
from reproowl.play import gaze, sight
from test_ai import brain, smart  # noqa: F401
from test_live import begin, game

LOOKS = {"seconds": 14, "checks": ["ui", "look"]}


async def shown(s, bug, **more):
    r = await s.finish(begin(s, game(s, "world", bug), **{**LOOKS, **more}), 90)
    return r | {"found": [(await s.http.get(f"/api/issues/{f['id']}")).json() for f in r["found"]]}


async def test_a_clean_room_is_looked_at_all_around_and_nothing_is_said(service):
    r = await shown(service, "")
    around = r["attempts"]["AI-TEST"][0]["data"]["around"]
    assert r["found"] == [] and len(around) >= 2 and all(len(x["shots"]) == 8 for x in around)


@pytest.mark.parametrize(
    "bug, check, word",
    [("float", "world", "Box"), ("pink", "pink", "hồng"), ("black", "blank", "đen"), ("flash", "flash", "chớp")],
)
async def test_a_fault_in_the_picture_is_found_and_the_retest_follows_the_fix(service, bug, check, word):
    r = await shown(service, bug)
    mine = [f for f in r["found"] if f["recipe"]["check"] == check]
    assert (
        mine
        and all(f["recipe"]["check"] == check for f in r["found"])
        and word in mine[0]["title"]
        and mine[0]["verdict"] == "REVIEW"
    ), r["found"]
    seen = mine[0]["id"]
    assert mine[0]["picture"] and (bug != "flash" or len(mine[0]["spot"]["frames"]) == 3)
    await service.finish((await service.http.post(f"/api/issues/{seen}/retest", json={})).json()["run_id"], 60)
    assert (await service.http.get(f"/api/issues/{seen}")).json()["retests"][-1]["outcome"] == "still_there"
    service.store.update("builds", f"world-{bug}", fault="")
    await service.finish((await service.http.post(f"/api/issues/{seen}/retest", json={})).json()["run_id"], 60)
    assert (await service.http.get(f"/api/issues/{seen}")).json()["status"] == "not_seen"


async def test_a_body_that_jumps_is_shown_frame_by_frame_and_looked_for_again(service):
    r = await shown(service, "limp")
    f = next(f for f in r["found"] if f["recipe"]["check"] == "motion")
    assert (
        f["title"] == "Nhân vật giật tư thế: Guard"
        and "71 độ" in f["observed"]["thấy"]
        and len(f["spot"]["strip"]) == 6
        and f["picture"].endswith(".jpg")
        and len(r["found"]) == 1
    ), r["found"]
    assert (await service.http.get(f["picture"])).status_code == 200
    await service.finish(
        (await service.http.post(f"/api/issues/{f['id']}/reproduce", json={"attempts": 1})).json()["run_id"], 90
    )
    i = (await service.http.get(f"/api/issues/{f['id']}")).json()
    assert (i["reproduced"], i["tried"]) == (1, 1) and len(i["repro"]["strip"]["frames"]) == 6
    assert "Từng khung hình" in (await service.http.get(f"/api/issues/{f['id']}/ticket")).text
    service.store.update("builds", "world-limp", fault="")
    await service.finish((await service.http.post(f"/api/issues/{f['id']}/retest", json={})).json()["run_id"], 60)
    assert (await service.http.get(f"/api/issues/{f['id']}")).json()["status"] == "not_seen"


async def test_a_button_missing_on_a_narrow_screen_is_found_and_checked_again_on_that_screen(service):
    r = await shown(service, "narrow", seconds=8, shapes=True)
    f = next(f for f in r["found"] if f["recipe"]["check"] == "gone")
    assert (
        "Bag" in f["title"]
        and set(f["spot"]["devices"]) == {"Máy tính bảng 4:3", "Máy gập mở 1,1:1"}
        and len(r["found"]) == 1
    )
    await service.finish((await service.http.post(f"/api/issues/{f['id']}/retest", json={})).json()["run_id"], 60)
    assert (await service.http.get(f"/api/issues/{f['id']}")).json()["retests"][-1]["outcome"] == "still_there"


async def test_a_layout_that_holds_on_every_shape_says_nothing(service):
    r = await shown(service, "", seconds=8, shapes=True)
    data = r["attempts"]["AI-TEST"][0]["data"]
    assert r["found"] == [] and {x["device"] for x in data["screens"]} >= set(gaze.SHAPES)


def test_a_window_has_the_games_own_way_up():
    assert gaze.frame_of("Máy tính bảng 4:3", [1280, 720]) == (1067, 800) and gaze.frame_of(
        "Máy tính bảng 4:3", [1080, 1920]
    ) == (645, 860)


def test_only_flat_unlit_pink_is_a_missing_shader(tmp_path):
    def said(paint):
        im = Image.new("RGB", (640, 360), (60, 70, 80))
        paint(ImageDraw.Draw(im))
        im.save(tmp_path / "a.png")
        return [f["check"] for f in sight.faults(tmp_path / "a.png")]

    assert said(lambda d: d.rectangle([100, 100, 200, 200], fill=(255, 0, 255))) == ["pink"]
    assert said(lambda d: d.rectangle([100, 100, 104, 104], fill=(255, 0, 255))) == []
    assert (
        said(
            lambda d: [
                d.line([100 + x, 100, 100 + x, 200], fill=(180 + x // 2, 20 + x // 3, 180 + x // 2)) for x in range(140)
            ]
        )
        == []
    )  # a neon sign with shades
    assert said(lambda d: None) == ["blank"]


async def test_what_an_ai_calls_unreal_is_asked_again_with_the_names_of_things_and_stays_a_question(smart):
    from reproowl import paths

    claim, sure = (
        {"thing": "Thùng hàng", "what": "treo giữa không trung", "box": [400, 300, 600, 500]},
        {
            "thing": "Thùng hàng",
            "place": "Giữa phòng",
            "usual": "Thùng phải nằm trên kệ",
            "under": "khoảng trống",
            "fault": "in the air",
        },
    )
    smart.script(
        play=["Walk", "Enter", "Walk"],
        missions=[{"card": "", "goal": "Đi quanh phòng", "until": [], "right": "", "why": ""}],
        problems={"problems": [claim]},
        usual=sure,
    )
    r = await smart.finish(begin(smart, game(smart, "world", ai=True), 40, checks=["look"]), 90)
    found = [(await smart.http.get(f"/api/issues/{f['id']}")).json() for f in r["found"]]
    mine = [f for f in found if f["expected"].get("cần") == sure["usual"]]
    assert mine and mine[0]["verdict"] == "REVIEW" and "lơ lửng" in mine[0]["title"]
    asked = (paths.home() / "asked.txt").read_text()
    assert "THINGS IN VIEW, as the game names them: Shelf" in asked and "red frame" in asked


async def test_a_doubt_that_does_not_survive_the_second_look_is_dropped(smart):
    fine = {"thing": "Biển", "place": "Trên tường", "usual": "Gắn trên tường", "under": "tường", "fault": "fine"}
    smart.script(
        play=["Walk", "Enter", "Walk"],
        missions=[{"card": "", "goal": "Đi quanh phòng", "until": [], "right": "", "why": ""}],
        problems={"problems": [{"thing": "Biển", "what": "lơ lửng", "box": [0, 0, 100, 100]}]},
        usual=fine,
    )
    r = await smart.finish(begin(smart, game(smart, "world", ai=True), 30, checks=["look"]), 90)
    assert not [f for f in r["found"] if f["recipe"].get("check") == "look"]


@pytest.mark.parametrize("bug, kept", [("", True), ("held", False)])
async def test_the_games_own_world_has_the_last_word_on_what_hangs_in_the_air(smart, bug, kept):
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
        play=["Enter", "Bag"],
        missions=[{"card": "", "goal": "Đi quanh kho", "until": [], "right": "", "why": ""}],
        problems={"problems": [claim]},
        usual=sure,
    )
    r = await smart.finish(begin(smart, game(smart, "depot", bug, ai=True), 30, checks=["look"]), 90)
    assert any("lơ lửng" in f["title"] for f in r["found"]) is kept


def test_what_is_meant_by_a_frame_is_held_only_when_all_of_it_is():
    box = [0.4, 0.4, 0.6, 0.6]
    assert sight.held(box, [[0.38, 0.38, 0.24, 0.24, 1]]) and not sight.held(box, [[0.38, 0.38, 0.24, 0.24, 0]])
    assert not sight.held(box, [])  # an older plugin measures nothing, so nothing is known
    assert sight.held(box, [[0, 0, 0.1, 0.1, 1]])  # a frame around bare wall
    assert not sight.held(box, [[0, 0, 1, 1, 1], [0.4, 0.4, 0.2, 0.2, 0]])  # a loose box in front of a wall that stands
    assert sight.held([0.55, 0.55, 0.6, 0.6], [[0.3, 0.3, 0.4, 0.4, 1]])  # a leaf of the plant


def test_a_box_in_a_half_lands_where_it_is_in_the_whole(tmp_path):
    Image.new("RGB", (1000, 500), (40, 40, 40)).save(tmp_path / "a.png")
    whole, left, right = sight.parts(tmp_path / "a.png")
    assert sight.placed([500, 0, 1000, 1000], right[1]) == [0.7, 0, 1, 1] and sight.placed(
        [1000, 1000, 0, 0], left[1]
    ) == [0, 0, 0.6, 1]
    assert (
        sight.same([0.1, 0.1, 0.3, 0.3], [0.12, 0.1, 0.3, 0.32])
        and sight.same([0.1, 0.1, 0.5, 0.5], [0.2, 0.2, 0.3, 0.3])
        and not sight.same([0, 0, 0.1, 0.1], [0.5, 0.5, 0.6, 0.6])
    )
    assert len(sight.close_up(tmp_path / "a.png", [0.99, 0.99, 1, 1])) == 2


def test_a_flash_is_cut_out_and_named_by_which_way_it_goes(tmp_path):
    from PIL import Image, ImageDraw
    from reproowl.play import sight

    def frame(name, door, text=False):
        im = Image.new("RGB", (480, 270), (60, 70, 80))
        ImageDraw.Draw(im).rectangle([180, 60, 300, 220], fill=door)
        if text:  # what is new and stays is not the flash
            ImageDraw.Draw(im).rectangle([20, 20, 140, 50], fill="white")
        im.save(tmp_path / name)
        return tmp_path / name

    a, white, black, b = (
        frame("a.png", (40, 50, 90)),
        frame("w.png", (150, 160, 190), True),
        frame("k.png", (0, 0, 0), True),
        frame("b.png", (42, 52, 92), True),
    )
    cuts, where = tmp_path / "cuts.png", tmp_path / "where.png"
    assert (
        sight.flashed(a, white, b, cuts, where) == "loé sáng" and sight.flashed(a, black, b, cuts, where) == "tối sầm"
    )
    w, h = Image.open(cuts).size
    assert 3 * 120 <= w <= 3 * 190 and 160 <= h <= 220 and Image.open(where).size == (480, 270)
    assert sight.flashed(a, a, b, tmp_path / "none.png", where) == "" and not (tmp_path / "none.png").exists()
