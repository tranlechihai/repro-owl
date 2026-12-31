"""The whole game, stretch by stretch: drawn from its documents, played in order, and gone on with the next time."""

from reproowl.brain import journey, mind
from test_ai import brain, smart  # noqa: F401
from test_live import begin, game

WAY = [
    {
        "chapter": "Nhiệm vụ 1",
        "title": t,
        "goal": f"Làm {t}",
        "done": "",
        "right": "Tiến độ được giữ",
        "source": "docs/flow.md",
    }
    for t in ("Vào nhà", "Mở tủ", "Thoát ra")
]


def test_documents_about_play_are_read_and_everything_else_is_left_alone(tmp_path):
    for name, text in {
        "docs/LUONG-GAME.md": "# Màn 1\n" + "Đi tới cửa. " * 40,
        "docs/CONTRIBUTING.md": "x" * 500,
        "Library/mission.md": "x" * 500,
        ".git/quest.md": "x" * 500,
        "README.md": "Trò chơi " * 60,
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    (tmp_path / "ProjectSettings").mkdir()
    (tmp_path / "ProjectSettings/EditorBuildSettings.asset").write_text(
        "  m_Scenes:\n  - enabled: 1\n    path: Assets/Menu.unity\n  - enabled: 0\n    path: Assets/Old.unity\n"
    )
    m = journey.material(tmp_path)
    assert [d["name"] for d in m["docs"]] == ["docs/LUONG-GAME.md", "README.md"] and m["scenes"] == ["Menu"]
    assert (
        all(len(x) <= journey.PIECE for x in journey.pieces("# A\n" + "a" * 20000 + "\n# B\nb"))
        and "".join(journey.pieces("# A\na\n# B\nb")) == "# A\na\n# B\nb"
    )


async def test_a_long_game_is_played_in_order_and_the_next_run_goes_on_where_the_last_stopped(smart, monkeypatch):
    name = game(smart, "rpg", ai=True)

    async def way(self, p, docs, scenes, scripts):
        return WAY

    monkeypatch.setattr(mind.Mind, "stretches", way)
    drawn = (await smart.http.post("/api/journey", json={"project_id": name})).json()
    assert drawn["all"] == 3 and drawn["reached"] == 0 and drawn["stretches"][0]["next"] and not drawn["drawing"]
    smart.script(
        play=["done"],
        answer={"because": "ghi 1", "cause": "none", "answer": "held", "title": "", "observed": "", "severity": "P2"},
    )
    assert not journey.goes_on(smart.store, name, name)
    r = await smart.finish(begin(smart, name, 60, checks=[], journey=True), 90)
    now = (await smart.http.get(f"/api/journey?project={name}")).json()
    assert (
        [s["times"] for s in now["stretches"]] == [1, 1, 1]
        and now["reached"] == 3
        and now["stretches"][0]["run"] == r["run_id"]
    )
    assert [m["title"] for m in r["attempts"]["AI-TEST"][0]["data"]["missions"]] == [w["title"] for w in WAY]
    assert journey.goes_on(smart.store, name, name)
    again = (await smart.http.post(f"/api/journey/{now['stretches'][1]['id']}/again")).json()
    assert [s["status"] for s in again["stretches"]][1:] == ["new", "new"] and again["reached"] == 1
    redrawn = (await smart.http.post("/api/journey", json={"project_id": name})).json()
    assert redrawn["reached"] == 1  # what was reached under the same title stays so
    await smart.finish(begin(smart, name, 6, checks=[]), 60)
    assert not journey.goes_on(smart.store, name, name)  # another test began a new game over that save


async def test_a_stretch_nobody_gets_through_keeps_those_after_it_waiting(smart):
    name = game(smart, "rpg", ai=True)
    for n, w in enumerate(WAY, 1):
        smart.store.insert("stretches", project=name, n=n, at="x", **w)
    smart.script(play=["nonsense"])
    smart.runner  # noqa: B018
    r = await smart.finish(begin(smart, name, 26, checks=[], journey=True), 90)
    now = journey.about(smart.store, name)
    assert [s["status"] for s in now["stretches"]] == ["missed", "new", "new"] and now["stretches"][0][
        "next"
    ].startswith("đã thử 1 lần")
    assert r["attempts"]["AI-TEST"][0]["data"]["missions"][-1]["result"] in (
        "chưa thử, còn kẹt ở chặng trước",
        "chưa thử, hết giờ",
    )


def test_a_run_that_goes_on_does_not_wipe_the_save():
    from types import SimpleNamespace as N

    from reproowl.play.engine import Play

    goes = lambda **auto: Play._goes_on(N(case=N(steps=[{"auto": auto}])))
    assert goes(journey=True, resume=True) and not goes(journey=True, resume=False) and not goes()


async def test_what_the_game_went_past_is_counted_and_not_looked_for_again(smart, monkeypatch):
    name = game(smart, "rpg", ai=True)
    for n, w in enumerate(WAY, 1):
        smart.store.insert("stretches", project=name, n=n, at="x", **w)
    asked, logs = [], []

    async def where(self, p, ahead, log, state, picture):
        asked.append(len(ahead))
        logs.append(log)
        return (2, "the game shows the third task") if len(ahead) == 3 else (0, "")

    monkeypatch.setattr(mind.Mind, "whereabouts", where)
    smart.script(
        play=["Attack"],
        answer={"because": "ghi 1", "cause": "none", "answer": "held", "title": "", "observed": "", "severity": "P2"},
    )
    r = await smart.finish(begin(smart, name, 40, checks=[], journey=True), 90)
    now = journey.about(smart.store, name)
    assert [s["status"] for s in now["stretches"]][:2] == ["held", "held"] and now["stretches"][2]["status"] in (
        "missed",
        "new",
    )
    assert asked[0] == 3 and 1 in asked  # from then on it was after the third one only
    assert not logs[0][0].startswith("(earlier)") and logs[asked.index(1)][0].startswith(
        "(earlier)"
    )  # and it still knew what it had done
    assert [m["result"] for m in r["attempts"]["AI-TEST"][0]["data"]["missions"]][:2] == ["tới đích", "tới đích"]
