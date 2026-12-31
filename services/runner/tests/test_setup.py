import json

import pytest
from reproowl.server import setup

MANIFEST = {
    "dependencies": {"com.unity.ugui": "2.0.0"},
    "scopedRegistries": [{"name": "Kho của tôi", "url": "https://example.com", "scopes": ["a.b"]}],
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "HUB", tmp_path / "hub.json")
    p = tmp_path / "Game Của Tôi"
    for d in ("Assets", "Packages", "ProjectSettings"):
        (p / d).mkdir(parents=True)
    (p / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.3.11f1\n")
    (p / "ProjectSettings/ProjectSettings.asset").write_text("  productName: Game\n")
    (p / "Packages/manifest.json").write_text(json.dumps(MANIFEST))
    (tmp_path / "hub.json").write_text(
        json.dumps({"schema_version": "v1", "data": {str(p): {}, str(tmp_path / "gone"): {}}})
    )
    return p


async def put(service, path, what):
    return await service.http.post("/api/setup", json={"path": str(path), "what": what})


async def test_the_plugin_goes_in_and_out_and_nothing_else_changes(service, project):
    before = (await service.http.get("/api/setup")).json()
    assert [p for p in before["unity_projects"] if p["path"] == str(project)] == [
        {"path": str(project), "plugin": False, "claude": False}
    ]
    assert (await put(service, project, "plugin")).json()["plugin"] is True
    data = json.loads((project / "Packages/manifest.json").read_text())
    where = data["dependencies"].pop("com.reproowl.unity")
    assert where.startswith("file:/") and where.endswith("packages/com.reproowl.unity") and data == MANIFEST
    assert (await put(service, project, "unplug")).json()["plugin"] is False
    assert json.loads((project / "Packages/manifest.json").read_text()) == MANIFEST
    assert sorted(f.name for f in (project / "Packages").iterdir()) == ["manifest.json"]


async def test_claude_is_added_next_to_the_servers_already_there(service, project):
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"unity": {"command": "relay"}}}))
    assert (await put(service, project, "claude")).json()["claude"] is True
    servers = json.loads((project / ".mcp.json").read_text())["mcpServers"]
    assert servers["unity"] == {"command": "relay"} and servers["reproowl"]["args"][0].endswith(
        "services/mcp/server.py"
    )


async def test_a_file_it_cannot_read_is_left_alone(service, project, tmp_path):
    (project / ".mcp.json").write_text("{ // của tôi\n")
    assert (await put(service, project, "claude")).status_code == 400
    assert (project / ".mcp.json").read_text() == "{ // của tôi\n"
    assert (await put(service, tmp_path, "plugin")).status_code == 400  # not a Unity project
    assert (await put(service, project, "format")).status_code == 422


async def test_projects_count_their_open_problems(service):
    assert all(p["open_problems"] == 0 for p in (await service.http.get("/api/projects")).json())
    await service.run(service.build("bad", "wrong_ok"))
    issues, projects = (await service.http.get("/api/issues")).json(), (await service.http.get("/api/projects")).json()
    assert [i["status"] for i in issues] == ["open"] and sum(p["open_problems"] for p in projects) == 1, projects
