"""The user's own AI server: what is asked of it, what is believed, and what never leaves the machine unasked."""

import asyncio
import base64
import json
import stat
from io import BytesIO

import httpx
import pytest
from PIL import Image
from reproowl import paths
from reproowl.brain import ai


class Server:
    """Speaks the OpenAI format as badly as asked."""

    def __init__(
        self, models=("Qwen3.8-27B",), key="", ways=("json_schema", "json_object", None), sees=True, template=True
    ):
        self.models, self.key, self.ways, self.sees, self.template, self.asked = models, key, ways, sees, template, []

    def __call__(self, request):
        if self.key and request.headers.get("authorization") != f"Bearer {self.key}":
            return httpx.Response(401, json={})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        body = json.loads(request.content)
        self.asked.append(body)
        if "chat_template_kwargs" in body and not self.template:
            return httpx.Response(400, text="unknown field chat_template_kwargs")
        if (body.get("response_format") or {}).get("type") not in self.ways:
            return httpx.Response(400, text="response_format is not supported")
        content, colour = body["messages"][1]["content"], "green"
        if isinstance(content, list):
            picture = Image.open(BytesIO(base64.b64decode(content[1]["image_url"]["url"].split(",")[1])))
            colour = ("yellow" if picture.getpixel((5, 5))[0] > 128 else "blue") if self.sees else "yellow"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": f'<think>hm {{</think>```json\n{{"colour": "{colour}"}}\n```'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 9, "completion_tokens": 3},
            },
        )


@pytest.fixture
def local(home, monkeypatch):
    monkeypatch.delenv("REPROOWL_PROVIDERS", raising=False)
    monkeypatch.delenv("REPROOWL_AI_KEY", raising=False)
    ai._loaded.clear()
    p = ai.load("local")

    def on(server):
        real = httpx.AsyncClient
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(server), **kw))
        return p

    yield on
    ai._loaded.clear()


async def test_it_takes_the_address_key_and_model_and_tries_them(local):
    server = Server(key="s3cret")
    p = local(server)
    s = await p.connect("http://192.168.1.20:8000/v1/", "s3cret")
    assert (s["state"], s["model"], s["images"], s["json"], s["url"]) == (
        "ready",
        "Qwen3.8-27B",
        True,
        "schema",
        "http://192.168.1.20:8000",
    )
    assert "s3cret" not in json.dumps(s) and "s3cret" not in (paths.home() / "ai/settings.json").read_text()
    assert stat.S_IMODE((paths.home() / "ai/key").stat().st_mode) == 0o600


async def test_a_wrong_key_is_said_plainly(local):
    s = await local(Server(key="right")).connect("http://localhost:8000", "wrong")
    assert s["state"] == "failed" and "khóa" in s["error"]


@pytest.mark.parametrize("ways,found", [(("json_object", None), "object"), ((None,), "plain")])
async def test_a_server_without_schemas_still_works(local, ways, found):
    s = await local(Server(ways=ways, template=False)).connect("http://localhost:8000", "")
    assert (s["state"], s["json"]) == ("ready", found)


async def test_a_model_that_only_pretends_to_see_is_not_believed(local):
    s = await local(Server(sees=False)).connect("http://localhost:8000", "")
    assert s["state"] == "ready" and not s["images"]


async def test_several_models_need_a_choice(local):
    p = local(Server(models=("a", "b")))
    s = await p.connect("http://localhost:8000", "")
    assert s["state"] == "failed" and s["models"] == ["a", "b"]
    assert (await p.connect("http://localhost:8000", None, "b"))["state"] == "ready"


@pytest.mark.parametrize(
    "url,near",
    [
        ("http://127.0.0.1:1234", True),
        ("http://10.0.0.5:1234", True),
        ("http://100.101.1.2:80", True),
        ("http://box.local", True),
        ("https://api.example.com", False),
        ("http://127.0.0.1.evil.com", False),
        ("http://8.8.8.8", False),
    ],
)
async def test_game_data_leaves_the_network_only_when_agreed(local, url, near):
    server = Server()
    p = local(server)
    if near:
        assert (await p.connect(url, ""))["state"] == "ready"
    else:
        with pytest.raises(ValueError):
            await p.connect(url, "")
        assert not server.asked and not p.url
        assert (await p.connect(url, "", outside=True))["outside"]


async def test_a_waiting_game_goes_before_background_work(local):
    p = local(Server())
    gate = type(p.gate)(2) if p.gate else None
    order = []

    async def work(name, rank, hold=0.02):
        await gate.enter(rank)
        order.append(name)
        await asyncio.sleep(hold)
        gate.leave()

    await asyncio.gather(work("long", 1, 0.05), work("back 1", 1), work("back 2", 1), work("move", 0))
    assert order.index("move") < order.index("back 1") and gate.inside == 0
