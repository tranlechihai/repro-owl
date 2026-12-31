import asyncio
import json

import pytest


def verdicts(r):
    return {c["id"]: c["verdict"] for c in r["cases"]}


async def test_a_clean_build_passes_and_leaves_a_report(service):
    r = await service.run(service.build("good"))
    assert (r["status"], verdicts(r)) == ("COMPLETED", {"T01": "PASS", "T02": "PASS", "T03": "SKIP"})
    text = (await service.http.get(f"/api/runs/{r['run_id']}/report")).text
    assert "Không áp dụng" in text and "No longer in the game" in text


async def test_a_planted_fault_fails_only_its_rule_and_a_retest_closes_it(service):
    r = await service.run(service.build("bad", "wrong_ok"))
    assert verdicts(r) == {"T01": "PASS", "T02": "FAIL", "T03": "SKIP"}
    (issue,) = r["summary"]["issues"]
    assert (issue["rule"], issue["reproduced"], issue["valid_retries"]) == ("R1", 2, 2)
    good = service.build("good")
    again = (await service.http.post(f"/api/issues/{issue['issue_id']}/retest", json={"new_build_id": good})).json()
    assert verdicts(await service.finish(again["run_id"])) == {"T01": "PASS", "T02": "PASS"}
    (seen,) = (await service.http.get("/api/issues")).json()
    assert seen["status"] == "not_seen" and seen["retests"][0]["outcome"] == "not_seen"
    for d, want in (("duplicate", "closed"), ("", "not_seen")):  # taking a decision back restores what the retest found
        assert (await service.http.post(f"/api/issues/{seen['id']}/decision", json={"decision": d})).json()[
            "status"
        ] == want
    assert (
        "chặn phát hành" in (await service.http.get(f"/api/runs/{r['run_id']}")).json()["advice"]
    )  # the old build is still bad
    assert "Không thấy vi phạm" in (await service.http.get(f"/api/runs/{again['run_id']}")).json()["advice"]


async def test_a_retest_that_cannot_run_leaves_the_issue_open(service):
    r = await service.run(service.build("bad", "wrong_ok"))
    issue = r["summary"]["issues"][0]["issue_id"]
    again = (
        await service.http.post(f"/api/issues/{issue}/retest", json={"new_build_id": service.build("mute", "no_input")})
    ).json()
    await service.finish(again["run_id"])
    (seen,) = (await service.http.get("/api/issues")).json()
    assert (seen["status"], seen["retests"][0]["outcome"]) == ("open", "not_tested")


@pytest.mark.parametrize(
    "fault,want,says",
    [
        ("hang_up", "BLOCKED", "Mất kết nối"),
        ("silent", "BLOCKED", "heartbeat"),
        ("no_input", "BLOCKED", "thiếu khả năng: input"),
        ("wrong_build", "BLOCKED", "Sai bản"),
        ("crash", "FAIL", "tự thoát"),
    ],
)
async def test_trouble_is_never_a_pass(service, fault, want, says):
    if fault == "silent":  # give it something to wait for while the heartbeat is gone
        (service.home / "games/toy/cases/T01.yaml").write_text(
            "id: T01\ntitle: Wait\nsteps:\n  - wait: {when: [door.open == true], timeout: 10}\n"
        )
    r = await service.run(service.build("b", fault), ["T01"], limits={"reproduce_attempts": 0})
    assert verdicts(r)["T01"] == want
    assert says in " ".join(a["reason"] for a in r["attempts"]["T01"])
    assert "Không thấy vi phạm" not in r["advice"]


async def test_closing_an_issue_is_not_the_same_as_no_issue(service):
    r = await service.run(service.build("bad", "wrong_ok"), ["T02"])
    await service.http.post(
        f"/api/issues/{r['summary']['issues'][0]['issue_id']}/decision",
        json={"decision": "intended", "note": "on purpose"},
    )
    assert "đã đóng" in (await service.http.get(f"/api/runs/{r['run_id']}")).json()["advice"]


async def test_the_player_is_opened_again_after_losing_it(service):
    done = await service.run(service.build("b", "hang_up_once"), ["T01"])
    assert verdicts(done)["T01"] == "PASS" and [a["kind"] for a in done["attempts"]["T01"]] == ["lost", "first"]


@pytest.mark.parametrize("lost", ["ack", "result", "both"])
async def test_a_lost_answer_does_not_press_twice(service, lost):
    (service.home / "games/toy/cases/T01.yaml").write_text(
        "id: T01\ntitle: One press\nsteps:\n  - pause: 0.6\n  - tap: {ui: Right, ms: 0}\n  - check: {rule: R2, expect: [presses == 1], within: 0.5}\n"
    )
    name = await service.start(service.build("b"), ["T01"], limits={"reproduce_attempts": 0})
    while not (service.runner.play and service.runner.play.session and service.runner.play.session.state):
        await asyncio.sleep(0.01)
    service.runner.play.session.drop_next = {"ack", "result"} if lost == "both" else {lost}
    r = await service.finish(name)
    log = next((service.home / "home/evidence").glob("*/T01-1/events.jsonl")).read_text()
    assert verdicts(r)["T01"] == "PASS" and "dropped_for_test" in log
    assert ("ask_again" in log) == (lost != "ack")


async def test_save_survives_closing_the_game(service):
    assert verdicts(await service.run(service.build("b"), ["T04"]))["T04"] == "PASS"


async def test_unsure_is_review_and_unseen_is_blocked(service):
    r = await service.run(service.build("b"), ["T05", "T06"])
    assert verdicts(r) == {"T05": "REVIEW", "T06": "BLOCKED"}


async def test_same_request_same_run(service):
    b = service.build("b")
    assert await service.start(b, ["T01"], request_id="j-1") == await service.start(b, ["T01"], request_id="j-1")


async def test_stop_running_and_queued(service):
    b = service.build("b")
    first, second = await service.start(b, ["T01", "T02"]), await service.start(b, ["T01"])
    while service.store.run(int(first[1:]))["status"] != "RUNNING":
        await asyncio.sleep(0.01)
    for name in (second, first):
        await service.http.post(f"/api/runs/{name}/stop", json={"reason": "enough"})
    assert [(await service.finish(n))["status"] for n in (first, second)] == ["CANCELLED", "CANCELLED"]
    assert service.runner.play is None
    assert verdicts(await service.run(b, ["T01"]))["T01"] == "PASS"  # the queue goes on


async def test_a_restart_keeps_reports_and_does_not_invent_results(home):
    from conftest import Service

    one = await Service(home).up()
    b = one.build("b")
    done = await one.run(b, ["T01"])
    cut = await one.start(b, ["T02"])
    while one.store.run(int(cut[1:]))["status"] != "RUNNING":
        await asyncio.sleep(0.01)
    await one.down()
    two = await Service(home).up()
    try:
        assert (await two.finish(done["run_id"]))["summary"] == done["summary"]
        assert "T01" in (await two.http.get(f"/api/runs/{done['run_id']}/report")).text
        r = await two.finish(cut)
        assert "Chưa đủ bằng chứng" in (await two.http.get(f"/api/runs/{cut}/report")).text
        assert (
            r["status"] == "PARTIAL" and "PASS" not in str(verdicts(r)["T02"]) and "Chưa đủ bằng chứng" in r["advice"]
        )
    finally:
        await two.down()


async def test_exploring_with_and_without_a_model(service):
    b = service.build("b")
    for mode in ("off", "mock"):
        r = await service.run(b, mode="chaos", ai_mode=mode)
        assert verdicts(r)["T07"] == "PASS"
    routes = (await service.http.get("/api/routes?project=toy")).json()
    assert routes[0]["current"] and routes[0]["moves"] > 5
    await service.http.post("/api/routes/forget", json={"project_id": "toy", "build_id": b})
    assert not (await service.http.get("/api/routes?project=toy")).json()[0]["current"]  # kept as history


async def test_sharing_is_the_owners_choice(service):
    r = await service.run(service.build("bad", "wrong_ok"), ["T02"])
    issue, name = r["summary"]["issues"][0]["issue_id"], r["run_id"]
    get = lambda path: service.http.get("/mcp-api" + path)
    assert (await get(f"/report/{name}")).status_code == 200
    assert (await get(f"/report/{name}?view=full")).status_code == 403
    assert (await get(f"/evidence/{issue}?kind=replay")).json()["replay"]["case"] == "T02"
    assert (await get(f"/evidence/{issue}?kind=images")).status_code == 403
    file = service.home / "games/toy/profile.yaml"
    file.write_text(file.read_text().replace('"summary"', "off"))
    for path in (f"/report/{name}", f"/status/{name}", f"/bugs/{name}", f"/evidence/{issue}", "/runs?project_id=toy"):
        assert (await get(path)).status_code == 403, path
    assert (await service.http.post("/mcp-api/start", json={"project_id": "toy", "build_id": "bad"})).status_code == 403


async def test_only_this_machine_and_only_evidence(service):
    for headers in ({"host": "evil.example"}, {"origin": "https://evil.example"}):
        assert (await service.http.get("/api/projects", headers=headers)).status_code == 403
    r = await service.run(service.build("b"), ["T01"])
    for path in ("..%2freproowl.db", "%2e%2e/reproowl.db", f"{r['run_id']}/T01-1/save.json", "/etc/passwd"):
        assert (await service.http.get("/files/" + path)).status_code == 404, path
    assert (await service.http.get(f"/files/{r['run_id']}/T01-1/replay.json")).status_code == 200


async def test_nonsense_is_refused_before_it_is_queued(service):
    b = service.build("b")
    for body in (
        {"build_id": "nope"},
        {"suite": ["NOPE"]},
        {"mode": "wild"},
        {"limits": {"wall_minutes": -1}},
        {"limits": {"shell": 1}},
    ):
        assert (
            await service.http.post("/api/runs", json={"project_id": "toy", "build_id": b, **body})
        ).status_code == 400, body
    assert service.store.all("select * from runs") == []


async def test_tokens_never_reach_the_disk(service):
    await service.run(service.build("b"), ["T01"])
    for f in (service.home / "home/evidence").rglob("*.json*"):
        assert '"token"' not in f.read_text()
    assert json.loads(next((service.home / "home/evidence").glob("*/run.json")).read_text())["artifacts"]


async def test_shutting_down_while_a_run_is_being_stopped_still_ends(home):
    """The stop and the shutdown both cancel the same case; the second must not be lost in the first."""
    from conftest import Service

    s = await Service(home).up()
    name = await s.start(s.build("b1", "hang"), ["T01"])
    while not (s.runner.jobs and s.runner.jobs[int(name[1:])].case_task):
        await asyncio.sleep(0.02)
    s.runner.stop(int(name[1:]), "người dùng")
    await asyncio.sleep(0)
    await asyncio.wait_for(s.down(), 15)
    assert s.runner.task.done()
