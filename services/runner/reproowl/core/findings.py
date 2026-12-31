"""What a tester brings back: one entry per real problem, however many phones or runs it was seen on, with the way to see it again."""

import hashlib
import json
import re

from reproowl import paths
from reproowl.core.store import Store, now, run_name

KINDS = {
    "ui": "UI",
    "perf": "Hiệu năng",
    "model": "Model 3D",
    "logic": "Logic",
    "look": "Hình ảnh",
    "error": "Lỗi code",
}
RULES = {
    "ui": "SYS-A01",
    "perf": "SYS-A02",
    "model": "SYS-A03",
    "logic": "SYS-A04",
    "look": "SYS-A04",
    "error": "SYS-A06",
}
UI = {  # what was measured -> (headline, severity)
    "cut": ("Bị cắt ở mép màn hình", "P1"),
    "notch": ("Nằm dưới tai thỏ hoặc ngoài vùng an toàn", "P2"),
    "covered": ("Nút bị thứ khác che", "P1"),
    "overlap": ("Hai nút đè lên nhau", "P2"),
    "small": ("Nút quá nhỏ so với ngón tay", "P3"),
    "text": ("Chữ không vừa khung", "P2"),
    "glyph": ("Font thiếu chữ", "P1"),
    "sprite": ("Ảnh bị mất", "P1"),
}
MODEL = {
    "script": "Script bị mất",
    "reference": "Tham chiếu bị mất",
    "mesh": "Lưới hỏng hoặc thiếu",
    "material": "Thiếu vật liệu",
    "shader": "Shader hỏng",
    "texture": "Texture nặng",
    "normals": "Normal sai",
    "uv": "Thiếu UV",
    "heavy": "Quá nhiều tam giác",
    "collider": "Collider quá nặng",
    "scale": "Tỉ lệ hoặc vị trí bất thường",
    "bones": "Mất xương",
    "clip": "Động tác không khớp model",
    "loop": "Động tác lặp bị giật",
    "lod": "LOD sai",
}
SEEN = ("open", "sent", "fixed", "not_seen", "closed")


def finding(
    kind: str,
    key: list,
    title: str,
    severity: str,
    what: str,
    spot: dict,
    recipe: dict,
    sure=True,
    expected=None,
    shot=None,
) -> dict:
    """`sure`: measured, so it stands on its own. Otherwise it is the AI's impression and a person decides."""
    return {
        "kind": kind,
        "key": key,
        "title": title[:160],
        "severity": severity,
        "what": what[:600],
        "spot": spot,
        "recipe": recipe,
        "sure": sure,
        "expected": expected or {},
        "shot": shot,
    }


def ident(project: str, f: dict) -> str:
    return (
        "iss-"
        + hashlib.sha256(
            json.dumps([project, f["kind"], *f["key"]], ensure_ascii=False, default=str).encode()
        ).hexdigest()[:12]
    )


def log(store: Store, issue: str, who: str, what: str, **data):
    store.insert("issue_log", issue=issue, at=now(), who=who, what=what, data=data)


async def recognise(store: Store, mind, project: str, found: list[dict]):
    """The AI words the same fault differently each time, so what it says is held against the list. Decisions already taken (closed, intended) then hold too."""
    for f in found:
        if f["recipe"].get("check") not in ("claim", "seen", "crash") or store.one(
            "select id from issues where id=?", ident(project, f)
        ):
            continue
        old = [
            i
            for i in store.all(
                "select id, title, observed, spot, recipe from issues where project=? and kind=? and coalesce(decision,'')<>'duplicate' order by status='closed', last_run desc limit 60",
                project,
                f["kind"],
            )
            if json.loads(i["recipe"] or "{}").get("check") == f["recipe"]["check"]
        ][:25]
        say = lambda title, what, spot: f"{title}: {what} (screen {spot.get('screen', '?')})"
        if same := next((i for i in old if i["title"].strip().lower() == f["title"].strip().lower()), None):
            f["known"] = same["id"]  # the very same words need no judge
            continue
        try:
            n = await mind.twin(
                say(f["title"], f["what"], f["spot"]),
                [
                    say(
                        i["title"],
                        (json.loads(i["observed"] or "{}") or {}).get("thấy", ""),
                        json.loads(i["spot"] or "{}"),
                    )
                    for i in old
                ],
            )
        except (TimeoutError, ValueError, RuntimeError):
            continue  # listed twice is better than not listed
        if n >= 0:
            f["known"], f["title"] = old[n]["id"], old[n]["title"]


def keep(store: Store, project: str, build: str, number: int, case: str, folder: str, found: list[dict]) -> list[str]:
    """Into the list of problems: a known one is seen again, a new one is opened. One that was thought fixed comes back open."""
    ids = []
    for f in found:
        id_ = f.get("known") or ident(project, f)
        spot = {**f["spot"], "folder": folder, "shot": f["shot"]}
        old = store.one("select status, spot from issues where id=?", id_)
        verdict = "FAIL" if f["sure"] else "REVIEW"
        if old:
            again = old["status"] in ("not_seen", "fixed")
            before = json.loads(old["spot"] or "{}")
            if before.get("devices") and spot.get("devices"):
                spot["devices"] = (
                    list(dict.fromkeys(spot["devices"] + before["devices"])) if not again else spot["devices"]
                )
            store.update(
                "issues",
                id_,
                last_run=number,
                build=build,
                status="open" if again else old["status"],
                spot=spot,
                recipe=f["recipe"],
                observed={"thấy": f["what"]},
                severity=f["severity"],
                title=f["title"],
            )
            if again:
                log(store, id_, "owl", "Lỗi quay lại", run=run_name(number))
        else:
            store.insert(
                "issues",
                id=id_,
                project=project,
                case_id=case,
                rule=RULES[f["kind"]],
                severity=f["severity"],
                verdict=verdict,
                title=f["title"],
                signature=id_[4:],
                status="open",
                first_run=number,
                last_run=number,
                build=build,
                expected=f["expected"],
                observed={"thấy": f["what"]},
                evidence=[],
                kind=f["kind"],
                spot=spot,
                recipe=f["recipe"],
            )
            log(store, id_, "owl", "Phát hiện", run=run_name(number))
        ids.append(id_)
    return ids


def of_layout(seen: dict, path: list, place: str, label: str) -> list[dict]:
    """{(kind, object): {"what","text","devices":{name: (what, rect, shot)}}} -> findings."""
    result = []
    for (kind, thing), s in seen.items():
        title, severity = UI[kind]
        names = list(s["devices"])
        first = names[0]
        what, rect, shot = s["devices"][first]
        tail = thing.split("/")[-1]
        said = f' "{s["text"][:40]}"' if s["text"] else ""
        result.append(
            finding(
                "ui",
                [kind, thing],
                f"{title}: {tail}{said}",
                severity,
                f"{what} trên {first}"
                + (f" và {len(names) - 1} máy khác" if len(names) > 1 else "")
                + f", ở màn {label}",
                {
                    "object": thing,
                    "screen": label,
                    "devices": names,
                    "rect": rect,
                    "measure": {d: v[0] for d, v in s["devices"].items()},
                },
                {"path": path, "place": place, "label": label, "device": first, "check": kind, "object": thing},
                expected={"cần": "Nhìn thấy đủ, không bị che và bấm được trên mọi máy"},
                shot=shot,
            )
        )
    return result


def of_models(answer: dict) -> list[dict]:
    shots = {s["asset"]: s for s in answer.get("shots") or []}
    grouped = {}
    for f in answer.get("findings") or []:  # twenty screws of one model with the same fault are one problem
        grouped.setdefault((f["kind"], f["asset"]), []).append(f)
    result = []
    for (kind, asset), all_ in grouped.items():
        f, name = min(all_, key=lambda x: x["severity"]), asset.split("/")[-1]
        result.append(
            finding(
                "model",
                [kind, asset],
                f"{MODEL.get(kind, kind)}: {name}",
                f["severity"],
                f["what"]
                + (f" ({f['object'].split('/')[-1]})" if f["object"] else "")
                + (f", và {len(all_) - 1} chỗ khác" if len(all_) > 1 else ""),
                {
                    "asset": asset,
                    "object": f["object"],
                    "places": [{"object": x["object"], "what": x["what"]} for x in all_[:20]],
                    **views(shots.get(f.get("from") or asset)),
                },
                {"asset": f.get("from") or asset, "about": asset, "check": kind},
                shot=(shots.get(f.get("from") or asset) or {}).get("file"),
            )
        )
    return result


def views(shot: dict | None) -> dict:
    return {"views": shot["views"]} if shot and shot.get("views") else {}


def length(metres: float) -> str:
    return (
        f"{metres:.1f} m".replace(".", ",")
        if metres >= 1
        else f"{metres * 100:.0f} cm"
        if metres >= 0.02
        else f"{metres * 1000:.0f} mm"
    )


OFF = 2  # times beyond the smallest or largest real one: games draw things a little larger, not twice


def of_size(shot: dict, real: dict) -> dict | None:
    """`real`: how long such a thing is in life. A prefab counts as it is and as it is placed; a bare model only as it is placed, since nobody sees it otherwise."""
    placed = shot.get("placed") or ([1, 1] if shot["asset"].endswith(".prefab") else None)
    if not placed:
        return None
    small, large = (max(shot["size"]) * by for by in placed)
    if small >= real["from"] / OFF and large <= real["to"] * OFF:
        return None
    wrong, name = small if small < real["from"] / OFF else large, shot["asset"].split("/")[-1]
    return finding(
        "model",
        ["size", shot["asset"]],
        f"Cỡ không giống thật: {name}",
        "P2",
        f"{real['thing']} dài {length(wrong)}, ngoài đời khoảng {length(real['from'])} tới {length(real['to'])}",
        {"asset": shot["asset"], **views(shot)},
        {"asset": shot["asset"], "about": shot["asset"], "check": "size", "placed": bool(shot.get("placed"))},
        sure=False,
        expected={"cần": f"Dài khoảng {length(real['from'])} tới {length(real['to'])}"},
        shot=shot["file"],
    )


GARBAGE = 8_000  # bytes a frame from one call


def call(path: str) -> str:
    """The method in a profiler path: `Assembly-CSharp.dll!Shop::Card.Update() [Invoke]` -> `Card.Update()`."""
    parts = [p for p in path.split("/") if "()" in p] or path.split("/")
    return re.sub(r"\s*\[.*\]$", "", parts[-1].split("!")[-1].split("::")[-1]).strip()


def of_perf(perf: list[dict], phone: bool, path: list, where: str) -> list[dict]:
    """Numbers from the Editor are heavier than on a phone's build, so the limits speak of causes and proportions, not of a phone's FPS."""
    result, calls = [], {}
    for p in perf:
        for s in p.get("slow") or []:
            top = next((c for c in s.get("calls") or [] if c.get("name")), None)
            if top and top["ms"] >= s["ms"] * 0.25:  # a frame that is slow all over has no culprit
                calls.setdefault(call(top.get("path") or top["name"]), []).append(
                    (s["ms"], top, s.get("path_at", len(path)))
                )
    for name, all_ in calls.items():
        worst = max(all_, key=lambda a: a[0])
        if len(all_) < 2 and worst[0] < 120:
            continue
        result.append(
            finding(
                "perf",
                ["slow", name],
                f"Khựng hình do {name}",
                "P2" if worst[0] >= 100 else "P3",
                f"{len(all_)} lần, nặng nhất {worst[0]:.0f} ms, riêng lệnh này {worst[1]['ms']} ms",
                {
                    "call": name,
                    "stack": worst[1].get("path", ""),
                    "times": len(all_),
                    "ms": round(worst[0]),
                    "screen": where,
                },
                {"path": path[: worst[2]], "check": "slow", "call": name},
                expected={"cần": "Mỗi khung dưới 50 ms"},
            )
        )
    if not perf:
        return result
    mean = lambda k: sum(p.get(k) or 0 for p in perf) / len(perf)
    looks = [
        p for p in perf if p.get("garbage")
    ]  # who left it is known only where Unity's profiler runs, and only then is it the game's own
    left = {}
    for p in looks:
        for g in p["garbage"]:
            left[g["path"]] = left.get(g["path"], 0) + g["bytes"] / len(looks)
    for path_, bytes_ in sorted(left.items(), key=lambda x: -x[1])[:3]:
        if bytes_ > GARBAGE:
            name = call(path_)
            result.append(
                finding(
                    "perf",
                    ["garbage", name],
                    f"Tạo rác bộ nhớ mỗi khung: {name}",
                    "P3",
                    f"trung bình {bytes_ / 1024:.0f} KB mỗi khung, sẽ gây khựng khi dọn rác (nên gần 0)",
                    {"call": name, "stack": path_, "value": round(bytes_), "screen": where},
                    {"path": path, "check": "garbage", "call": name, "limit": GARBAGE},
                )
            )
    for key, limit, title, say in (
        ("draw_calls", 250 if phone else 2000, "Quá nhiều lệnh vẽ", lambda v: f"trung bình {v:.0f} lệnh vẽ mỗi khung"),
        (
            "triangles",
            600_000 if phone else 5_000_000,
            "Quá nhiều tam giác trên màn hình",
            lambda v: f"trung bình {v / 1000:.0f} nghìn tam giác mỗi khung",
        ),
        (
            "set_pass",
            120 if phone else 600,
            "Đổi vật liệu quá nhiều",
            lambda v: f"trung bình {v:.0f} SetPass mỗi khung",
        ),
    ):
        v = mean(key)
        if v > limit:
            result.append(
                finding(
                    "perf",
                    [key],
                    title,
                    "P3",
                    say(v) + f" (mức khuyên dùng dưới {limit:,})".replace(",", "."),
                    {"value": round(v), "limit": limit, "screen": where},
                    {"path": path, "check": key, "limit": limit},
                )
            )
    return result


def brief(i: dict) -> str:
    """The problem as Claude Code should read it: what, where, how to see it again."""
    spot, recipe = i["spot"], i["recipe"]
    o = [
        f"{i['id']} [{i['severity']}] {i['title']}",
        f"Loại: {KINDS.get(i['kind'], 'Logic')}. "
        + (
            "Đo được."
            if i["verdict"] == "FAIL"
            else "Đo được, nhưng có thể là cố ý."
            if i["recipe"].get("check") in ("flash", "pink", "blank", "world", "gone", "stuck", "motion")
            else "AI nghi ngờ, chưa chắc là lỗi."
        ),
        "Thấy: " + "; ".join(str(v) for v in i["observed"].values()),
    ]
    for name, key in (
        ("Đối tượng", "object"),
        ("File", "asset"),
        ("Màn hình", "screen"),
        ("Lệnh", "call"),
        ("Đường gọi", "stack"),
    ):
        if spot.get(key):
            o.append(f"{name}: {spot[key]}")
    if spot.get("devices"):
        o.append("Máy bị: " + ", ".join(spot["devices"]))
    if spot.get("log"):
        o.append("Log:\n" + spot["log"])
    again = i.get("repro") or {}
    if again.get("tried"):
        o.append(
            f"Tái hiện: bị {again['hits']}/{again['tried']} lần, chạy lại từ đầu trên build {again['build']} ({again['run']})"
            + (", các bước dưới là đường ngắn nhất tìm được" if again.get("path") is not None else "")
        )
    if recipe.get("path"):
        start = recipe["path"][0].get("start")
        if start and start["save"]:
            o.append(f"Bắt đầu từ save: {paths.evidence() / start['save']}")
        o.append("Các bước: " + " > ".join(step(s) for s in recipe["path"][-25:]))
    strip = again.get("strip") or spot.get("strip") and {"folder": spot["folder"], "frames": spot["strip"]}
    if strip:
        o.append(
            f"Từng khung hình quanh lúc đó: {len(strip['frames'])} ảnh trong {paths.evidence() / strip['folder']}, từ {strip['frames'][0]['file']} tới {strip['frames'][-1]['file']}, lúc bị lỗi là "
            + min(strip["frames"], key=lambda x: abs(x["ms"]))["file"]
        )
    if again.get("clip"):
        o.append(f"Clip: {paths.evidence() / again['clip']}")
    if again.get("log") and not spot.get("log"):
        o.append("Log lúc tái hiện:\n" + again["log"][:1500])
    return "\n".join(o)


def step(s: dict) -> str:
    kind, body = next(iter(s.items()))
    if kind == "start":
        return "mở game với save lúc đó" if body.get("save") else "chơi tiếp từ giữa game (không giữ được save lúc đó)"
    if kind == "drag":
        return "kéo từ {:.2f}, {:.2f} tới {:.2f}, {:.2f}".format(*body["from"], *body["to"])
    if kind == "push":
        side = (
            ("sang phải" if body["to"][0] > body["from"][0] else "sang trái")
            if abs(body["to"][0] - body["from"][0]) > abs(body["to"][1] - body["from"][1])
            else "lên"
            if body["to"][1] < body["from"][1]
            else "xuống"
        )
        return f"đẩy cần điều khiển {side} và giữ {body['seconds']:.0f} giây"
    if kind == "beat":
        return (
            "nhấn giữ rồi thả" if body.get("held") else "chạm"
        ) + f" đều mỗi {body['every']:.2f} giây trong {body['seconds']:.0f} giây"
    if kind == "back":
        return "bấm nút quay lại của máy"
    if not isinstance(body, dict):
        return {
            "pause": f"đợi {body} giây",
            "home": f"bấm Home, đợi {body} giây rồi mở lại game",
            "relaunch": "tắt hẳn rồi mở lại game",
        }.get(kind, f"{kind} {body}")
    return {"tap": "bấm ", "hold": "giữ ", "key": "phím ", "walk_to": "đi tới ", "look_at": "nhìn "}.get(
        kind, kind + " "
    ) + str(body.get("ui") or body.get("object") or body.get("key") or _spot(body.get("at") or body.get("point")))


def _spot(at) -> str:
    return "điểm " + ", ".join(f"{v:.2f}" for v in at) if at else ""
