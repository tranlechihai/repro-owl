"""One problem, played again from the start: how often it comes back, the shortest way there, and a moving picture for whoever has to fix it."""

import asyncio
import io
import json
import textwrap
import time

from PIL import Image, ImageDraw, ImageFont, ImageOps

from reproowl.core import findings
from reproowl.core.profile import BadProfile
from reproowl.core.store import now, run_name

TIMES = 3
SHORTER = 8  # launches spent on looking for a shorter way
AFTER = 5  # new problems played again by themselves after a test
STILL = (
    "slow",
    "garbage",
    "draw_calls",
    "triangles",
    "set_pass",
)  # measured over a stretch of play: a shorter one measures something else
FONTS = ("/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


# ---------------------------------------------------------------- the moving picture


class Reel:
    """Collects the live picture while a way is walked, with what is being pressed and where."""

    EVERY, MOST, WIDE, FRAMES = 0.15, 1200, 540, 90

    def __init__(self, play):
        self.play, self.frames, self.said = play, [], ""
        self.task = asyncio.create_task(self._watch())

    def say(self, k, all_, step):
        self.said = f"{k}/{all_}  {findings.step(step)}"

    async def _watch(self):
        last = 0
        while True:
            try:
                file = self.play.folder / "live.jpg"
                at = file.stat().st_mtime_ns
                if at != last and len(self.frames) < self.MOST:
                    last = at
                    when, xy = getattr(self.play.session, "pointed", None) or (0, None)
                    self.frames.append(
                        (time.monotonic(), file.read_bytes(), self.said, xy if time.monotonic() - when < 0.7 else None)
                    )
            except OSError:
                pass
            await asyncio.sleep(self.EVERY)

    async def end(self, name=None) -> str | None:
        self.task.cancel()
        await asyncio.wait({self.task})
        if not name or len(self.frames) < 2:
            return None
        return name if await asyncio.to_thread(self._write, self.play.folder / name) else None

    def _write(self, file) -> bool:
        most = len(self.frames)
        kept = (
            self.frames
            if most <= self.FRAMES
            else [self.frames[round(k * (most - 1) / (self.FRAMES - 1))] for k in range(self.FRAMES)]
        )
        pictures, times = [], []
        font = next((ImageFont.truetype(f, 17) for f in FONTS if _there(f)), None) or ImageFont.load_default(17)
        size = None
        for n, (at, raw, said, xy) in enumerate(kept):
            try:
                p = Image.open(io.BytesIO(raw)).convert("RGB")
            except OSError:  # caught half written
                continue
            if size is None:
                wide = min(self.WIDE, p.width) if p.width >= p.height else min(self.WIDE * 2 // 3, p.width)
                size = (wide, max(1, round(p.height * wide / p.width)))
            p = ImageOps.pad(p, size)
            if xy:
                x, y = xy[0] * size[0], xy[1] * size[1]
                d = ImageDraw.Draw(p)
                for r, colour in ((19, "black"), (17, "white"), (16, "white")):
                    d.ellipse((x - r, y - r, x + r, y + r), outline=colour, width=2)
            page = Image.new("RGB", (size[0], size[1] + 30), "#1b1b1b")
            page.paste(p, (0, 0))
            ImageDraw.Draw(page).text((10, size[1] + 5), said[: size[0] // 9], font=font, fill="white")
            pictures.append(page.quantize(160))
            times.append(
                int(min(1200, max(80, (kept[n + 1][0] - at) * 1000))) if n + 1 < len(kept) else 2000
            )  # waiting is cut short, the end stays a while
        if len(pictures) < 2:
            return False
        pictures[0].save(file, save_all=True, append_images=pictures[1:], duration=times, loop=0, optimize=False)
        return True


def _there(path) -> bool:
    try:
        with open(path, "rb"):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------- a shorter way


def units(path: list) -> list[list]:
    """The way in pieces that belong together: a press with the waiting after it."""
    out = []
    for s in path:
        if "pause" in s and out:
            out[-1].append(s)
        else:
            out.append([s])
    return out


def length(path: list) -> int:
    return sum("pause" not in s and "start" not in s for s in path)


def shorter(path: list, trail: list):
    """Ways worth trying, the boldest first. trail[k] is the screen before step k: coming back to a screen means what lay between may be left out."""
    head, rest = (path[:1], path[1:]) if path and "start" in path[0] else ([], path)
    places, blocks, at = [], units(rest), len(head)
    for b in blocks:
        places.append(trail[at] if at < len(trail) else None)
        at += len(b)
    places.append(trail[at] if at < len(trail) else None)
    flat = lambda keep: head + [s for b in keep for s in b]
    n = len(blocks)
    loops = sorted(
        ((j - i, i, j) for i in range(n) for j in range(i + 1, n + 1) if places[i] and places[i] == places[j]),
        reverse=True,
    )
    for _, i, j in loops[:4]:
        yield flat(blocks[:i] + blocks[j:])
    size = n // 2
    while size >= 1:
        for i in range(0, n, size):
            yield flat(blocks[:i] + blocks[i + size :])
        size //= 2


async def shorten(path: list, trail: list, shows, most=SHORTER) -> list:
    """`shows(way)` plays it once and gives the screens it passed when the problem came, otherwise None."""
    seen, tries, found = {json.dumps(path, sort_keys=True)}, 0, True
    while found and tries < most:
        found = False
        for way in shorter(path, trail):
            key = json.dumps(way, sort_keys=True)
            if key in seen:
                continue
            if tries >= most:
                break
            seen.add(key)
            tries += 1
            if (passed := await shows(way)) is not None:
                path, trail, found = way[: len(passed)], passed, True
                break
    return path


# ---------------------------------------------------------------- the whole of it


def begin(runner, issue: dict, build: str, times: int = 0) -> dict:
    """times 0: only whether it is still there."""
    recipe = issue["recipe"]
    if times and "asset" in recipe:
        raise BadProfile("Lỗi model nằm ngay trong file, lần nào quét cũng thấy. Bấm Test lại là đủ.")
    options = {
        "recipe": recipe,
        "title": ("Tái hiện: " if times else "") + issue["title"],
        "devices": [recipe["device"]] if recipe.get("device") else [],
        **({"times": times} if times else {}),
    }
    return runner.start(
        issue["project"],
        build,
        "recheck",
        limits={"wall_minutes": 20} if times else None,
        parent_issue=issue["id"],
        options=options,
    )


def after(runner, number: int):
    """The problems of a test that were never played again, worst first, each on its own."""
    run = runner.store.run(number)
    if run["mode"] != "test" or run["status"] not in ("COMPLETED", "PARTIAL") or not (run["goal"] or {}).get("repeat"):
        return []
    rows = runner.store.all(
        "select id, project, title, recipe from issues where (first_run=? or last_run=? and repro='') and status='open' and kind not in ('model','perf') order by severity, verdict='FAIL' desc, rowid",
        number,
        number,
    )
    begun = []
    for r in rows:
        recipe = json.loads(r["recipe"] or "{}")
        if len(begun) >= AFTER or not recipe.get("check"):
            continue
        try:
            begun.append(begin(runner, {**r, "recipe": recipe}, run["build"], TIMES)["run_id"])
        except BadProfile:
            break  # the Editor was closed meanwhile
    return begun


async def reproduce(runner, number, p, build, folder, mind, end, options):
    """Counts first, then shortens. What was counted is kept whatever stops it later."""
    case, recipe, times, clock = p.cases["AI-RECHECK"], options["recipe"], options["times"], runner.jobs[number].clock
    got = {
        "hits": 0,
        "tried": 0,
        "clip": None,
        "strip": None,
        "log": "",
        "why": "",
        "path": None,
        "was": length(recipe.get("path") or []),
    }
    tries, trail, strict_at, own = 0, None, recipe.get("place"), False

    async def once(way, kind, say, strict=False, clip=False):
        nonlocal tries
        tries += 1
        case.steps = [
            {
                "recheck": {
                    "recipe": {**recipe, "path": way},
                    "clip": clip,
                    "strict": strict,
                    **({"at": strict_at} if strict and strict_at else {}),
                }
            }
        ]
        runner.jobs[number].lead = say + " · "
        out, _ = await runner._attempt(number, p, case, build, folder, tries, kind, {}, mind, end)
        mark = next((c["verdict"] for c in out.checks if c["rule"] == "SYS-A05"), None)
        again = out.data.get("again") or {}
        if mark == "FAIL" and again.get("clip"):
            got["clip"] = f"{folder.name}/{case.id}-{tries}/{again['clip']}"
        if mark == "FAIL" and again.get("strip"):
            got["strip"] = {"folder": f"{folder.name}/{case.id}-{tries}", "frames": again["strip"]}
        return {"FAIL": True, "PASS": False}.get(mark), again, out

    try:
        path = recipe.get("path") or []
        while got["tried"] < times and tries < times * 2 and clock.now() < end:
            still, again, out = await once(
                path, "repeat" if tries else "first", f"Lần {got['tried'] + 1}/{times}", clip=not got["clip"]
            )
            if still is None:
                got["why"] = out.reason or again.get("seen") or "AI không chắc có còn hay không"
                if out.refused or tries >= 2 and not got["tried"]:
                    break  # it is not going to get there the third time either
                continue
            got["tried"] += 1
            got["hits"] += still
            if still and again.get("used") and length(again["used"]) < length(path):
                path = got["path"] = again["used"]  # it came on the short way too: that one from now on
            if still:
                own = own or bool(again.get("own"))
                trail = trail or again.get("trail")
                got["log"] = got["log"] or again.get("log") or ""
                strict_at = strict_at or (again.get("place") if recipe.get("check") != "crash" else None)
        if got["tried"]:
            got["why"] = ""
        if got["hits"] and got["hits"] == got["tried"] and not own and trail and recipe.get("check") not in STILL:
            path = path[: len(trail)]  # nothing after the crash was needed

            async def shows(way):
                if clock.now() >= end:
                    return None
                still, again, _ = await once(
                    way, "shorter", f"Tìm đường ngắn hơn, đang còn {length(way)} bước", strict=True
                )
                return again.get("trail") if still else None

            short = await shorten(path, trail, shows) if length(path) > 1 else path
            if short != (recipe.get("path") or []):
                still, _, _ = await once(
                    short, "shorter", f"Xác nhận đường {length(short)} bước", strict=True, clip=True
                )
                got["path"] = short if still else None
    finally:
        keep(runner.store, number, build["id"], got)


def keep(store, number, build, got):
    issue = store.one("select * from issues where id=?", store.run(number)["parent_issue"])
    if issue is None:
        return
    told = f"bị {got['hits']}/{got['tried']} lần" if got["tried"] else "chưa tới lại được chỗ đó"
    if got["path"] is not None and length(got["path"]) < got["was"]:
        told += f", rút từ {got['was']} còn {length(got['path'])} bước"
    if got["tried"]:
        back = got["hits"] and issue["status"] in ("not_seen", "fixed")
        store.update(
            "issues",
            issue["id"],
            repro={**got, "run": run_name(number), "build": build, "at": now()},
            reproduced=got["hits"],
            tried=got["tried"],
            **({"status": "open"} if back else {}),
        )
    findings.log(
        store,
        issue["id"],
        "owl",
        f"Tái hiện: {told}" + (f" ({textwrap.shorten(got['why'], 160)})" if got["why"] else ""),
        run=run_name(number),
    )
