"""Looking through every frame of a film of the phone's screen: what flashed, what froze, and a strip the AI can read."""

import shutil
from pathlib import Path

from PIL import Image, ImageDraw

GRID = (48, 27)
CELLS = GRID[0] * GRID[1]
MOVED, FLASHED = 14, 40  # grey levels of a cell
STIRRED = 0.0005  # of a picture that has to differ after a press; one changed word on a button gives 0.004
SHARE = 0.06  # of the picture that has to flash; a bullet or a coin that flies past is smaller


def small(file: Path) -> bytes:
    with Image.open(file) as im:
        return im.convert("L").resize(GRID if im.width > im.height else GRID[::-1], Image.BOX).tobytes()


def share(a: bytes, b: bytes, by=MOVED) -> float:
    """How much of the picture differs."""
    return sum(abs(x - y) > by for x, y in zip(a, b)) / CELLS if len(a) == len(b) else 1.0


def changed(a: Path, b: Path, box=None) -> float:
    """How much of a picture, or of one spot of it, differs, seen finely enough for one short line of text."""
    cells = []
    for file in (a, b):
        with Image.open(file) as im:
            k = 320 / max(im.size)
            if box:
                im = im.crop(
                    (
                        round(box[0] * im.width),
                        round(box[1] * im.height),
                        max(1, round(box[2] * im.width)),
                        max(1, round(box[3] * im.height)),
                    )
                )
            cells.append(
                im.convert("L").resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BOX).tobytes()
            )
    return sum(abs(x - y) > 24 for x, y in zip(*cells)) / len(cells[0]) if len(cells[0]) == len(cells[1]) else 1.0


def identical(a: Path, b: Path) -> bool:
    """Nothing at all happened between two pictures. In colour: a switch may go from green to a red that is just as dark."""
    cells = []
    for file in (a, b):
        with Image.open(file) as im:
            k = 320 / max(im.size)
            size = max(1, round(im.width * k)), max(1, round(im.height * k))
            cells.append(im.convert("RGB").resize(size, Image.BOX).tobytes())
    if len(cells[0]) != len(cells[1]):
        return False
    return sum(abs(x - y) > 24 for x, y in zip(*cells)) < STIRRED * len(cells[0]) / 3


def answered(calm: Path, before: Path, after: Path) -> bool:
    """Whether a press changed anything. `calm` to `before` passed without a press: what moved there (a clock, coins that tick up) moves by itself and says nothing."""
    cells = []
    for file in (calm, before, after):
        with Image.open(file) as im:
            k = 320 / max(im.size)
            size = max(1, round(im.width * k)), max(1, round(im.height * k))
            cells.append(im.convert("L").resize(size, Image.BOX).tobytes())
    if len({len(c) for c in cells}) > 1:
        return True
    spot = lambda i: (i % size[0] // 8, i // size[0] // 8)
    alone = {spot(i) for i, (x, y) in enumerate(zip(cells[0], cells[1])) if abs(x - y) > 24}
    idle = sum(abs(x - y) > 24 for x, y in zip(cells[0], cells[1])) / len(cells[0])
    moved = [i for i, (x, y) in enumerate(zip(cells[1], cells[2])) if abs(x - y) > 24]
    if idle > 0.02:  # a lively picture: only a clear change is an answer
        return len(moved) / len(cells[0]) >= min(0.12, idle * 1.3)
    near = {(x + a, y + b) for x, y in alone for a in (-1, 0, 1) for b in (-1, 0, 1)}
    return sum(spot(i) not in near for i in moved) >= 3


def turned(before: Path, after: Path) -> float | None:
    """How far the view of a 3D world turned to the right between two pictures, in widths of the picture (left is below zero). None: no telling, such as after walking or a turn of more than half a view."""
    rows = []
    for file in (before, after):
        with Image.open(file) as im:
            im = (
                im.convert("L")
                .crop((0, int(im.height * 0.18), im.width, int(im.height * 0.6)))
                .resize((96, 14), Image.BOX)
            )
            rows.append([list(im.tobytes()[y * 96 : (y + 1) * 96]) for y in range(14)])
    a, b = rows
    off = {}
    for d in range(-62, 63):  # what stood at x + d stands at x now
        xs = range(max(0, -d), min(96, 96 - d))
        gap = [ra[x + d] - rb[x] for ra, rb in zip(a, b) for x in xs]
        mean = sum(gap) / len(gap)
        off[d] = sum(abs(g - mean) for g in gap) / len(gap)
    best = min(off, key=off.get)
    usual = sorted(off.values())[len(off) // 2]
    return best / 96 if off[best] < usual * 0.55 else None


def flashes(shots: list[tuple[int, bytes]]) -> list[int]:
    """Places in the list where for one to three frames a good part of the picture was something else, and then was as before."""
    found, skip = [], -1
    for i in range(1, len(shots) - 1):
        if i <= skip:
            continue
        before = shots[i - 1][1]
        if k := _blank_between(shots, i):
            found.append(i)
            skip = i + k
            continue
        for k in range(1, 4):
            if (
                i + k >= len(shots) or shots[i + k][0] - shots[i][0] > 140
            ):  # counted from the odd picture itself: a phone films only what changes, so the one before may be old
                break
            after = shots[i + k][1]
            moved = share(before, after, FLASHED // 2)
            if moved > SHARE * 3:
                continue  # not back to what it was: a cut or a fast moving picture, not a flash
            odd = (
                sum(
                    abs(before[c] - after[c]) <= FLASHED // 2
                    and all(abs(shots[i + n][1][c] - before[c]) > FLASHED for n in range(k))
                    for c in range(CELLS)
                )
                if len(before) == CELLS and all(len(shots[i + n][1]) == CELLS for n in range(k))
                else 0
            )
            if odd / CELLS >= max(
                SHARE, moved * 1.5
            ):  # things may move meanwhile, but far more must have come and gone
                found.append(i)
                skip = i + k
            break
    return found


def plain(cells: bytes) -> str:
    """The shade of a picture that is one colour all over, else nothing."""
    middle = sorted(cells)[len(cells) // 2]
    return f"plain {round(middle / 64)}" if sum(abs(c - middle) < 14 for c in cells) >= 0.95 * len(cells) else ""


def _blank_between(shots, i) -> int:
    """How many frames of plain white lie between two screens, when they come and go at once: no fade, a gap in the drawing. Plain black is how most games change scenes."""
    plain = lambda cells: (
        sum(c > 225 for c in cells) >= 0.95 * len(cells)
    )  # a film also shows the phone's black cut-out and round corners
    if plain(shots[i - 1][1]) or not plain(shots[i][1]):
        return 0
    for k in range(1, 5):
        if i + k >= len(shots) or shots[i + k][0] - shots[i][0] > 200:
            return 0
        if not plain(shots[i + k][1]):
            return (
                k
                if share(shots[i - 1][1], shots[i][1], 90) > 0.5
                and share(shots[i + k][1], shots[i + k - 1][1], 90) > 0.5
                else 0
            )
    return 0


def stalls(shots: list[tuple[int, bytes]], longest: int) -> list[tuple[int, int]]:
    """(milliseconds, how long): moments when a moving picture stood still. A phone films only what changes, so a still menu has gaps of its own: the picture must move right before and after."""
    out = []
    for i in range(3, len(shots) - 3):
        gap = shots[i + 1][0] - shots[i][0]
        near = [shots[j + 1][0] - shots[j][0] for j in (*range(i - 3, i), *range(i + 1, i + 3))]
        if (
            gap > longest
            and max(near) < 70
            and share(shots[i - 3][1], shots[i][1], 6) > 0.02
            and share(shots[i + 1][1], shots[i + 3][1], 6) > 0.02
        ):
            out.append((shots[i][0], gap))
    return out


def strip(shots: list[tuple[int, Path]], out: Path, most=6, zero=0) -> Path | None:
    """Frames spread over the film on one picture, oldest first, each with its second."""
    if not shots:
        return None
    pick = [
        shots[round(i * (len(shots) - 1) / max(1, min(most, len(shots)) - 1))] for i in range(min(most, len(shots)))
    ]
    pick = list(dict.fromkeys(pick))
    with Image.open(pick[0][1]) as im:
        w, h = im.size
    across = 3 if w > h else 6
    tw = 1260 // across
    th = round(tw * h / w)
    sheet = Image.new("RGB", (across * tw, -(-len(pick) // across) * th), (20, 20, 20))
    pen = ImageDraw.Draw(sheet)
    for n, (at, file) in enumerate(pick):
        with Image.open(file) as im:
            sheet.paste(im.convert("RGB").resize((tw - 4, th - 4)), (n % across * tw, n // across * th))
        x, y = n % across * tw + 4, n // across * th + 4
        pen.rectangle((x, y, x + 52, y + 16), fill=(0, 0, 0))
        pen.text((x + 4, y + 2), f"{(at - zero) / 1000:.1f}s", fill=(255, 255, 0))
    sheet.save(out, "JPEG", quality=86)
    return out


def moving(shots: list[tuple[int, Path]], out: Path, longest=480) -> Path | None:
    """A moving picture for the report."""
    frames = []
    for _, file in shots[-60:]:
        with Image.open(file) as im:
            im = im.convert("RGB")
            im.thumbnail((longest, longest))
            frames.append(im.quantize(96))
    if len(frames) < 2:
        return None
    each = max(40, min(250, (shots[-1][0] - shots[max(0, len(shots) - 60)][0]) // len(frames)))
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=each, loop=0)
    return out


def clear(folder: Path):
    shutil.rmtree(folder, ignore_errors=True)
