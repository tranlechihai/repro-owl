import json
import os

import yaml
from conftest import sent
from reproowl import paths
from reproowl.core import findings

A, B = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"


async def test_problems_go_to_the_conversation_that_was_picked(service, tmp_path):
    file = paths.games() / "toy/profile.yaml"
    data = yaml.safe_load(file.read_text())
    data["source"], data["mcp"] = {"path": "/Games/My_Game 2"}, {"report_sharing": "full", "share_media": True}
    file.write_text(yaml.safe_dump(data))
    folder = tmp_path / "claude/-Games-My-Game-2"
    folder.mkdir(parents=True)
    for n, (id_, lines) in enumerate(
        (
            (A, [{"type": "ai-title", "aiTitle": "Sửa cửa hàng"}, {"type": "custom-title", "customTitle": "Cửa hàng"}]),
            (B, [{"type": "user", "text": "bí mật"}]),
        )
    ):
        (folder / f"{id_}.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
        os.utime(folder / f"{id_}.jsonl", (1000 + n, 1000 + n))
    (folder / "notes.jsonl").write_text("{}")
    got = (await service.http.get("/api/sessions", params={"project": "toy"})).json()
    assert [(s["id"], s["title"]) for s in got] == [(B, "Chưa có tên"), (A, "Cửa hàng")]
    (i,) = findings.keep(
        service.store,
        "toy",
        "x",
        1,
        "T01",
        "f",
        [findings.finding("logic", ["k"], "Mất tiền", "P1", "coins -5", {}, {"path": [], "check": "logic"})],
    )
    sent.clear()
    r = (await service.http.post("/api/send", json={"ids": [i], "session": A})).json()
    assert (
        r["opened"]
        and r["link"].endswith(f"&session={A}")
        and "&" not in r["link"].removesuffix(f"&session={A}").split("?", 1)[1]
    )
    assert sent[0][0] == "/Games/My_Game 2" and sent[0][2] == A and "Mất tiền" in sent[0][1]
    assert (
        await service.http.post("/api/send", json={"ids": [i], "session": "22222222-2222-3333-4444-555555555555"})
    ).status_code == 400
    assert (await service.http.post("/api/send", json={"ids": [i], "session": "x&prompt=y"})).status_code == 422
