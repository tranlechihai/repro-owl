import pytest
from reproowl.core import room
from reproowl.scheduler import jobs


@pytest.fixture
def watchful(monkeypatch):
    monkeypatch.setattr(jobs, "WATCH", 0.05)


async def test_a_full_machine_starts_nothing(service, monkeypatch):
    monkeypatch.setattr(room, "_free", lambda path: 0.2)
    assert "0.2 GB" in (await service.http.get("/api/health")).json()["short"]
    r = await service.run(service.build("good"))
    assert r["status"] == "ERROR" and "Ổ trong" in r["reason"]


async def test_a_run_is_stopped_when_the_machine_runs_dry(watchful, service, monkeypatch):
    monkeypatch.setattr(room, "_free", lambda path: 5)  # too little to start on
    assert room.short() and not room.short(room.KEEP)
    monkeypatch.setattr(room, "_free", lambda path: 100)
    name = await service.start(service.build("good"))
    while (await service.http.get(f"/api/runs/{name}")).json()["status"] != "RUNNING":
        pass
    monkeypatch.setattr(room, "_pressure", lambda: 4)
    r = await service.finish(name)
    assert r["status"] == "CANCELLED" and "RAM" in r["reason"]
