"""
The user's own model, wherever it runs: any server that speaks the OpenAI chat format (vLLM, llama.cpp, LM Studio, Ollama, SGLang, a gateway).
Address, key and model name are given on the AI screen. ReproOwl downloads no model and starts none.
"""

import asyncio
import base64
import heapq
import ipaddress
import itertools
import json
import os
import re
import time
from io import BytesIO
from urllib.parse import urlparse

import httpx

from reproowl import paths
from reproowl.brain.ai import LocalAIProvider, Unready

TAILNET = ipaddress.ip_network("100.64.0.0/10")


class Gate:
    """So many questions at once and no more. A game that waits for its next move goes before work nobody is waiting for."""

    def __init__(self, size: int):
        self.size, self.inside, self.line, self.count = size, 0, [], itertools.count()

    async def enter(self, rank: int):
        # Work in the background leaves one place free, so a move never has to wait behind a long answer.
        room = self.size if rank == 0 or self.size == 1 else self.size - 1
        if self.inside < room and not self.line:
            self.inside += 1
            return
        turn = asyncio.get_running_loop().create_future()
        heapq.heappush(self.line, (rank, next(self.count), turn))
        self._next()
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self.leave()
            raise

    def leave(self):
        self.inside -= 1
        self._next()

    def _next(self):
        while self.line:
            rank, _, turn = self.line[0]
            if turn.done():
                heapq.heappop(self.line)
                continue
            if self.inside >= (self.size if rank == 0 or self.size == 1 else self.size - 1):
                return
            heapq.heappop(self.line)
            self.inside += 1
            turn.set_result(None)


def near(url: str) -> bool:
    """On this machine or in the user's own network."""
    host = urlparse(url).hostname or ""
    if host == "localhost" or host.endswith((".local", ".lan", ".internal", ".ts.net")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip in TAILNET


class Provider(LocalAIProvider):
    deep = True

    def __init__(self):
        self.root = paths.home() / "ai"
        self.http, self.state, self.error = None, "unknown", ""
        self.gate = Gate(self.slots)
        self.checking = asyncio.Lock()

    # ---------------------------------------------------------------- what the user gave

    @property
    def settings(self) -> dict:
        file = self.root / "settings.json"
        return json.loads(file.read_text("utf-8")) if file.exists() else {}

    @property
    def key(self) -> str:
        file = self.root / "key"
        return os.environ.get("REPROOWL_AI_KEY") or (file.read_text("utf-8").strip() if file.exists() else "")

    @property
    def slots(self) -> int:
        return max(1, min(16, int(self.settings.get("slots") or 2)))

    @property
    def url(self) -> str:
        return (self.settings.get("url") or "").rstrip("/")

    @property
    def name(self) -> str:
        return self.settings.get("model") or "chưa nối"

    @property
    def images(self) -> bool:
        return bool(self.settings.get("images"))

    @property
    def sharp(self) -> bool:
        return self.images

    def ready(self) -> bool:
        return bool(self.url and self.settings.get("model") and self.settings.get("works"))

    def save(self, **change):
        self.root.mkdir(parents=True, exist_ok=True)
        file = self.root / "settings.json"
        file.write_text(json.dumps({**self.settings, **change}, indent=1, ensure_ascii=False), "utf-8")

    def _keep(self, key: str):
        self.root.mkdir(parents=True, exist_ok=True)
        file = self.root / "key"
        file.unlink(missing_ok=True)
        if key:
            with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(key)

    def status(self) -> dict:
        s = self.settings
        return {
            "state": "missing"
            if not self.url
            else "checking"
            if self.checking.locked()
            else "ready"
            if self.ready()
            else "failed",
            "model": self.name if self.url else "",
            "url": self.url,
            "has_key": bool(self.key),
            "slots": self.slots,
            "busy": self.gate.inside,
            "waiting": len(self.gate.line),
            "images": self.images,
            "json": s.get("json", ""),
            "outside": bool(self.url) and not near(self.url),
            "error": self.error or s.get("error", ""),
            "models": s.get("models") or [],
            "speed": s.get("speed"),
        }

    async def capabilities(self):
        return {"text": True, "images": self.images, "cancel": True}

    # ---------------------------------------------------------------- trying it out

    async def connect(
        self, url: str, key: str | None, model: str = "", slots: int | None = None, outside=False
    ) -> dict:
        """Takes the address only after asking the server what it has and what it can do, with one real question of each kind."""
        url = url.strip().rstrip("/")
        for tail in ("/chat/completions", "/v1"):
            url = url.removesuffix(tail)
        if urlparse(url).scheme not in ("http", "https") or not urlparse(url).hostname:
            raise ValueError("Địa chỉ phải bắt đầu bằng http:// hoặc https://")
        if not near(url) and not outside:
            raise ValueError(
                "Địa chỉ này nằm ngoài máy và mạng của bạn. Đánh dấu đồng ý gửi ảnh và dữ liệu game ra ngoài nếu bạn muốn dùng."
            )
        async with self.checking:
            self.error = ""
            if key is not None:
                self._keep(key.strip())
            same = url == self.url
            self.save(
                url=url,
                works=False,
                error="",
                **({} if same else {"models": [], "model": ""}),
                **({"slots": slots} if slots else {}),
            )
            await self.close()
            self.gate = Gate(self.slots)
            try:
                listed = await self._http().get("/v1/models", timeout=15)
                if listed.status_code in (401, 403):
                    raise ValueError("Máy chủ từ chối khóa này" if self.key else "Máy chủ cần khóa")
                names = (
                    [m.get("id") for m in listed.json().get("data", []) if m.get("id")]
                    if listed.status_code == 200
                    else []
                )
                model = (
                    model.strip()
                    or (self.settings.get("model") if self.settings.get("model") in names else "")
                    or (names[0] if len(names) == 1 else next((n for n in names if "qwen" in n.lower()), ""))
                )
                self.save(models=names[:60], model=model)
                if not model:
                    raise ValueError(
                        "Chọn model muốn dùng" if names else "Máy chủ không cho biết có model nào, hãy tự gõ tên model"
                    )
                await self._try_out()
            except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:
                self.error = _why(e)
                self.save(works=False, error=self.error)
        return self.status()

    async def _try_out(self):
        """How this server wants a shape asked for, how fast it is, and whether it really sees."""
        schema = {
            "type": "object",
            "properties": {"colour": {"type": "string", "enum": ["red", "green", "blue", "yellow"]}},
            "required": ["colour"],
            "additionalProperties": False,
        }
        last = None
        for way in ("schema", "object", "plain"):
            self.save(json=way)
            try:
                began = time.monotonic()
                answer, _ = await self._ask("Answer in JSON.", "What colour is grass?", schema, [], 60, 0.0, False)
                if answer.get("colour") != "green":
                    raise ValueError("Model trả lời không đúng dạng cần")
                self.save(speed=round(time.monotonic() - began, 1))
                break
            except (ValueError, KeyError, RuntimeError) as e:
                last = e
        else:
            raise last
        from PIL import Image

        seen = 0
        for colour in ("yellow", "blue"):
            out = BytesIO()
            Image.new("RGB", (128, 128), colour).save(out, "JPEG")
            try:
                answer, _ = await self._ask(
                    "Answer in JSON.", "What colour is this picture?", schema, [out.getvalue()], 60, 0.0, False
                )
                seen += answer.get("colour") == colour
            except (ValueError, KeyError, RuntimeError, httpx.HTTPError):
                break
        self.save(images=seen == 2, works=True, error="")

    async def wake(self, deep=False):
        if not self.ready():
            raise Unready("Chưa nối AI. Mở trang AI và nhập địa chỉ máy chủ.")

    def _http(self) -> httpx.AsyncClient:
        if self.http is None:
            self.http = httpx.AsyncClient(
                base_url=self.url,
                timeout=httpx.Timeout(300, connect=10),
                headers={"Authorization": f"Bearer {self.key}"} if self.key else {},
                limits=httpx.Limits(max_connections=20),
            )
        return self.http

    async def close(self):
        http, self.http = self.http, None
        if http:
            await http.aclose()

    # ---------------------------------------------------------------- thinking

    orders = True  # `loose`: leave the order of the answer to the server

    async def think(
        self, system, user, schema, images=(), max_tokens=400, temperature=0.2, deep=False, rank=1, loose=False
    ):
        await self.wake()
        gate = self.gate
        await gate.enter(rank)
        try:
            return await self._ask(
                system,
                user,
                schema,
                [_small(i) for i in images] if self.images else [],
                max_tokens,
                temperature,
                deep,
                loose,
            )
        finally:
            gate.leave()

    async def _ask(self, system, user, schema, images: list[bytes], max_tokens, temperature, deep, loose=False):
        way, s = self.settings.get("json", "schema"), self.settings
        if not loose:
            schema = _ordered(schema)
            system += ORDER
        if way != "schema":
            system += (
                "\nAnswer with one JSON object and nothing else, in exactly this shape (JSON Schema): "
                + json.dumps(schema, ensure_ascii=False)
            )
        slow = bool(deep and s.get("reason"))  # a model that reasons first needs room for it
        body = {
            "model": s.get("model"),
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user},
                        *(
                            {
                                "type": "image_url",
                                "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()},
                            }
                            for i in images
                        ),
                    ]
                    if images
                    else user,
                },
            ],
            "max_tokens": max_tokens + (3000 if slow else 0) + (200 if way != "schema" else 0),
            "temperature": temperature,
        }
        if way == "schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            }
        elif way == "object":
            body["response_format"] = {"type": "json_object"}
        if s.get("template", True):  # Qwen thinks aloud unless told not to
            body["chat_template_kwargs"] = {"enable_thinking": slow}
        answer = await self._http().post("/v1/chat/completions", json=body)
        if answer.status_code == 400 and "chat_template_kwargs" in body and "template" in answer.text.lower():
            self.save(template=False)
            del body["chat_template_kwargs"]
            answer = await self._http().post("/v1/chat/completions", json=body)
        if answer.status_code != 200:
            raise RuntimeError(f"AI trả lời {answer.status_code}: {answer.text[:200]}")
        data = answer.json()
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        if s.get("trace"):
            with open(self.root / "trace.jsonl", "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "system": system,
                            "user": user,
                            "schema": schema,
                            "images": len(images),
                            "answer": text,
                            "end": choice.get("finish_reason"),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        if choice.get("finish_reason") == "length":
            raise ValueError("câu trả lời bị cắt vì quá dài")
        used = data.get("usage") or {}
        return (_json(text) if loose else _unordered(_json(text))), {
            "prompt": used.get("prompt_tokens", 0),
            "completion": used.get("completion_tokens", 0),
        }


ORDER = "\nIn the JSON each key has a letter and an underscore in front (`why` is `a_why`), which only keeps them in order: fill them in one after the other, the reasons before the answer that follows from them."


def _ordered(schema):
    """Some servers write the keys of an answer in alphabetical order whatever the schema says, and then the choice comes before the thought behind it. A letter in front keeps our order."""
    if not isinstance(schema, dict):
        return schema
    out = {k: _ordered(v) if k == "items" else v for k, v in schema.items()}
    if isinstance(schema.get("properties"), dict):
        name = {k: f"{chr(97 + i)}_{k}" for i, k in enumerate(schema["properties"])}
        out["properties"] = {name[k]: _ordered(v) for k, v in schema["properties"].items()}
        out["required"] = [name[k] for k in schema.get("required") or []]
    return out


def _unordered(value):
    if isinstance(value, dict):
        return {k[2:] if len(k) > 2 and k[1] == "_" else k: _unordered(v) for k, v in value.items()}
    return [_unordered(v) for v in value] if isinstance(value, list) else value


def _json(text: str) -> dict:
    """The answer itself, without the thinking before it or the fence around it."""
    text = re.sub(r"(?s)^.*</think>", "", text).strip()
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("câu trả lời không phải JSON")
    return json.loads(text[a : b + 1])


def _why(e: Exception) -> str:
    if isinstance(e, httpx.ConnectError):
        return "Không nối được tới máy chủ. Kiểm tra địa chỉ và xem máy chủ đã bật chưa."
    if isinstance(e, httpx.TimeoutException):
        return "Máy chủ không trả lời kịp"
    return str(e)[:300] or type(e).__name__


def _small(path: str | bytes, longest: int = 896) -> bytes:
    """Enough for a model to read a button, small enough to be quick. Who sends bytes has chosen the size already."""
    if isinstance(path, bytes):
        return path
    from PIL import Image

    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((longest, longest))
        out = BytesIO()
        image.save(out, "JPEG", quality=85)
        return out.getvalue()
