"""Faults a picture shows by itself, without an AI: the pink of a missing shader, and nothing drawn at all."""

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageStat

WIDE = 160


def _pink(r, g, b) -> bool:
    """Unity's own (255, 0, 255), with room for what colour grading does to it. Softer pinks are somebody's taste."""
    return r > 215 and b > 215 and g < 60 and abs(r - b) < 25


def empty(picture: str | Path) -> bool:
    """One colour all over, but for the phone's own black cut-out and the line at its lower edge: a game that is still starting."""
    with Image.open(picture) as im:
        dots = im.convert("L").resize((60, 60), Image.NEAREST).tobytes()
    middle = sorted(dots)[len(dots) // 2]
    return sum(abs(d - middle) <= 6 for d in dots) >= 0.975 * len(dots)


def faults(picture: str | Path) -> list[dict]:
    """[{check, title, what, rect, severity}]. Colours are read without blending, so a thin line is not smeared into something else."""
    with Image.open(picture) as im:
        im = im.convert("RGB")
        tall = max(1, round(im.height * WIDE / im.width))
        small = im.resize((WIDE, tall), Image.NEAREST)
    flat = ImageStat.Stat(small)
    if max(flat.stddev) < 1.5:
        shade = "đen" if max(flat.mean) < 12 else "trắng" if min(flat.mean) > 243 else "một màu"
        return [
            {
                "check": "blank",
                "title": f"Cả màn hình {shade}",
                "what": "không vẽ gì cả",
                "rect": [0, 0, 1, 1],
                "severity": "P1",
            }
        ]
    dots, left, best = small.load(), set(), []
    left = {(x, y) for y in range(tall) for x in range(WIDE) if _pink(*dots[x, y])}
    while left:
        todo, group = [left.pop()], []
        while todo:
            x, y = todo.pop()
            group.append((x, y))
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n in left:
                    left.remove(n)
                    todo.append(n)
        if len(group) > len(best):
            best = group
    if len(best) < WIDE * tall * 0.003:
        return []
    # A surface without a shader has no light on it: one flat pink. A pink dress or a neon sign has shades.
    seen = [dots[p] for p in best]
    if any(
        sorted(c[k] for c in seen)[len(seen) * 9 // 10] - sorted(c[k] for c in seen)[len(seen) // 10] > 14
        for k in range(3)
    ):
        return []
    xs, ys = [p[0] for p in best], [p[1] for p in best]
    return [
        {
            "check": "pink",
            "title": "Mảng hồng, có vẻ thiếu vật liệu hoặc shader",
            "what": f"{len(best) / WIDE / tall * 100:.1f}% màn hình là một màu hồng phẳng",
            "rect": [min(xs) / WIDE, min(ys) / tall, (max(xs) - min(xs) + 1) / WIDE, (max(ys) - min(ys) + 1) / tall],
            "severity": "P1",
        }
    ]


def dimmed(picture: str | Path, box: list[float], earlier: list[str | Path]) -> bool:
    """The same drawing stood here before, only brighter: a screen that waits behind an open box, darkened on purpose."""

    def spot(file):
        with Image.open(file) as im:
            size = im.size
            cut = im.convert("L").crop([round(v * size[k % 2]) for k, v in enumerate(box)])
        dots = cut.resize((48, 24), Image.BOX).tobytes()
        middle = sum(dots) / len(dots)
        return size, middle, [d - middle for d in dots]

    size, light, now = spot(picture)
    power = sum(d * d for d in now)
    for file in earlier:
        was_size, was_light, was = spot(file)
        strength = sum(d * d for d in was)
        if was_size != size or not power or not strength or light > 0.8 * was_light:
            continue
        if sum(a * b for a, b in zip(now, was)) / (power * strength) ** 0.5 > 0.9:
            return True
    return False


def contrast(picture: str | Path, box: list[float]) -> float:
    """The ratio between the light and the dark in one spot, counted as WCAG counts it: 1 is nothing to see, 21 is black on white."""
    with Image.open(picture) as im:
        w, h = im.size
        cut = im.convert("RGB").crop(
            (
                int(box[0] * w),
                int(box[1] * h),
                max(int(box[0] * w) + 2, int(box[2] * w)),
                max(int(box[1] * h) + 2, int(box[3] * h)),
            )
        )
    cut.thumbnail((240, 240))
    line = [(c / 3294.6 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4) for c in range(256)]
    light = sorted(
        0.2126 * line[r] + 0.7152 * line[g] + 0.0722 * line[b] for r, g, b in zip(*[iter(cut.tobytes())] * 3)
    )
    return (light[len(light) * 96 // 100] + 0.05) / (light[len(light) * 4 // 100] + 0.05)


def _jpeg(im: Image.Image, longest=1280) -> bytes:
    im = im.copy()
    im.thumbnail((longest, longest))
    out = BytesIO()
    im.save(out, "JPEG", quality=88)
    return out.getvalue()


def parts(picture: Path) -> list[tuple[bytes, tuple]]:
    """The whole view and its two halves, which overlap: a small thing is easier to see in a half. With each, where it lies in the whole (0 to 1)."""
    with Image.open(picture) as im:
        im = im.convert("RGB")
    w, h = im.size
    if w < h:  # a phone held upright: top and bottom
        return [
            (_jpeg(im), (0, 0, 1, 1)),
            (_jpeg(im.crop((0, 0, w, int(h * 0.6)))), (0, 0, 1, 0.6)),
            (_jpeg(im.crop((0, int(h * 0.4), w, h))), (0, 0.4, 1, 1)),
        ]
    return [
        (_jpeg(im), (0, 0, 1, 1)),
        (_jpeg(im.crop((0, 0, int(w * 0.6), h))), (0, 0, 0.6, 1)),
        (_jpeg(im.crop((int(w * 0.4), 0, w, h))), (0.4, 0, 1, 1)),
    ]


def placed(box: list[int], part: tuple) -> list[float]:
    """x1, y1, x2, y2 in thousandths of a part -> shares of the whole picture."""
    x1, x2, y1, y2 = *sorted((box[0], box[2])), *sorted((box[1], box[3]))
    left, top, right, bottom = part
    clip = lambda v: min(1.0, max(0.0, v))
    return [
        clip(left + x1 / 1000 * (right - left)),
        clip(top + y1 / 1000 * (bottom - top)),
        clip(left + x2 / 1000 * (right - left)),
        clip(top + y2 / 1000 * (bottom - top)),
    ]


def at_seam(box: list[float], part: tuple) -> bool:
    """Whether a thing ends where the picture was cut in halves. Cut by us, not by the game, and the other half shows all of it."""
    return any(0 < edge < 1 and abs(side - edge) < 0.012 for side, edge in zip(box, part))


def same(a: list[float], b: list[float]) -> bool:
    """Two frames around one thing: much of both, or one well inside the other."""
    size = lambda r: max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])
    both = size([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    return both > 0.35 * (size(a) + size(b) - both) or both > 0.7 * min(size(a), size(b)) > 0


def held(box: list[float], things: list[list[float]]) -> bool:
    """`things`: x, y, width, height and 1 when the game's own world says something solid holds it. False when something loose is in the frame, or when nothing was measured. In two real runs all eight things the AI saw hanging stood on something, two of its frames held bare wall."""
    area = lambda r: max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])
    meant = []
    for x, y, w, h, ok in things:
        t = [x, y, x + w, y + h]
        both = area([max(box[0], t[0]), max(box[1], t[1]), min(box[2], t[2]), min(box[3], t[3])])
        if both > 0.3 * (area(box) + area(t) - both) or both > 0.6 * area(box) > 0:
            meant.append(ok)
    return bool(things) and all(meant)


def close_up(picture: Path, box: list[float]) -> list[bytes]:
    """The whole view with the spot in a red frame, and the spot itself, larger and without the frame."""
    with Image.open(picture) as im:
        im = im.convert("RGB")
    w, h = im.size
    x1, y1, x2, y2 = box[0] * w, box[1] * h, box[2] * w, box[3] * h
    mx, my = max(60, (x2 - x1) * 0.6), max(60, (y2 - y1) * 0.6)
    near = im.crop((int(max(0, x1 - mx)), int(max(0, y1 - my)), int(min(w, x2 + mx)), int(min(h, y2 + my))))
    k = min(4, 900 / max(near.size))
    near = near.resize((max(1, int(near.width * k)), max(1, int(near.height * k))), Image.LANCZOS)
    ImageDraw.Draw(im).rectangle((x1 - 6, y1 - 6, x2 + 6, y2 + 6), outline=(255, 0, 0), width=max(3, w // 300))
    return [_jpeg(im), _jpeg(near, 900)]


def flashed(before: str | Path, during: str | Path, after: str | Path, out: str | Path, where: str | Path) -> str:
    """Cuts out where the middle picture differs from both others and lays the three cuts side by side in `out`; `where` is the whole middle picture with that part framed. Returns how it differs, in words, or nothing."""
    small, whole = [], []
    for f in (before, during, after):
        with Image.open(f) as im:
            whole.append(im.convert("RGB"))
            small.append(whole[-1].convert("L").resize((64, 36), Image.BOX))
    a, b, c = (list(x.tobytes()) for x in small)
    odd = [
        (i, y - x)
        for i, (x, y, z) in enumerate(zip(a, b, c))
        if (y - x) * (y - z) > 0 and min(abs(y - x), abs(y - z)) > 8
    ]
    if len(odd) < 6:
        return ""
    xs, ys = sorted(i % 64 for i, _ in odd), sorted(i // 64 for i, _ in odd)
    cut = len(odd) // 20  # a few stray points do not make the box bigger
    w, h = whole[1].size
    box = [
        max(0, xs[cut] - 2) * w // 64,
        max(0, ys[cut] - 2) * h // 36,
        min(64, xs[-1 - cut] + 3) * w // 64,
        min(36, ys[-1 - cut] + 3) * h // 36,
    ]
    cuts = [p.resize((w, h)).crop(box) for p in whole]
    k = min(1.0, 1500 / (3 * cuts[0].width), 800 / cuts[0].height)
    cw, ch = max(1, int(cuts[0].width * k)), max(1, int(cuts[0].height * k))
    sheet = Image.new("RGB", (cw * 3 + 24, ch), (128, 128, 128))
    for n, p in enumerate(cuts):
        sheet.paste(p.resize((cw, ch)), (n * (cw + 12), 0))
    sheet.save(out)
    framed = whole[1].copy()
    ImageDraw.Draw(framed).rectangle(
        [box[0], box[1], box[2] - 1, box[3] - 1], outline=(255, 210, 0), width=max(2, w // 200)
    )
    framed.save(where)
    up = sum(d > 0 for _, d in odd) / len(odd)
    return "loé sáng" if up > 0.8 else "tối sầm" if up < 0.2 else "bị vẽ khác đi"
