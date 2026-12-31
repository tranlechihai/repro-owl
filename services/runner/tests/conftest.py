import asyncio
import shutil
import socket
import sys
from pathlib import Path

import httpx
import pytest

FIX = Path(__file__).parent / "fixtures"
sys.path.append(str(FIX))

sent = []


@pytest.fixture
def home(tmp_path, monkeypatch):
    shutil.copytree(FIX / "games", tmp_path / "games")
    monkeypatch.setenv("REPROOWL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("REPROOWL_GAMES", str(tmp_path / "games"))
    monkeypatch.setenv("REPROOWL_UI", str(tmp_path / "none"))
    from reproowl.core import room
    from reproowl.play import player
    from reproowl.scheduler import coder
    from reproowl.server import claude

    monkeypatch.setattr(coder, "program", lambda: str(tmp_path / "claude-code"))  # never the real one
    monkeypatch.setattr(claude, "ROOT", tmp_path / "claude")
    monkeypatch.setattr(claude, "hand", lambda *a: sent.append(a) or True)  # never the real VS Code
    monkeypatch.setattr(room, "_free", lambda path: 100)  # the tests are not about this machine
    monkeypatch.setattr(room, "_pressure", lambda: 1)
    monkeypatch.setattr(player, "BEAT", 0.3)
    monkeypatch.setattr(player, "LOST_AFTER", 1.2)
    return tmp_path


class Service:
    """The real service on a free port, with the toy game as its build."""

    def __init__(self, home):
        self.home = home

    async def up(self):
        from reproowl.server.app import server

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = server(self.port)
        self.app = self.server.config.app
        self.store, self.runner = self.app.state.store, self.app.state.runner
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.02)
        self.http = httpx.AsyncClient(base_url=f"http://127.0.0.1:{self.port}", timeout=20)
        return self

    async def down(self):
        await self.http.aclose()
        self.server.should_exit = True
        await self.task

    def build(self, id_, fault=""):
        self.store.insert(
            "builds",
            id=id_,
            project="toy",
            command=[sys.executable, str(FIX / "toy_game.py")],
            args=[],
            fault=fault,
            commit_id="abc1234",
            created="2026-01-01T00:00:00+07:00",
        )
        return id_

    async def start(self, build, suite=None, **more):
        r = await self.http.post("/api/runs", json={"project_id": "toy", "build_id": build, "suite": suite, **more})
        assert r.status_code == 200, r.text
        return r.json()["run_id"]

    async def finish(self, name, seconds=40):
        for _ in range(int(seconds / 0.05)):
            r = (await self.http.get(f"/api/runs/{name}")).json()
            if r["status"] not in ("QUEUED", "STARTING", "RUNNING", "RECOVERING"):
                return r
            await asyncio.sleep(0.05)
        raise AssertionError("run did not finish")

    async def run(self, build, suite=None, **more):
        return await self.finish(await self.start(build, suite, **more))


@pytest.fixture
async def service(home):
    s = await Service(home).up()
    yield s
    await s.down()
