"""
How many planted faults does ReproOwl find without any AI, and how often does it cry wolf? Plays small games of four kinds, each fault in its
own copy, plus clean copies. The faults and the checks were written by the same people, so the score says the checks work, not how many faults
of a real game they would find.

    .venv/bin/python tests/bench.py [seconds each game gets] [only names containing this]
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE / "fixtures")]
from arcade import KINDS, PLANTED  # noqa: E402

CLEAN = 3  # clean copies of each game


def project(root: Path, kind: str, bug: str, name: str):
    folder = root / "games" / name
    (folder / "cases").mkdir(parents=True)
    (folder / "rules.yaml").write_text("{}\n")
    (folder / "profile.yaml").write_text(
        f'project_id: {name}\ntitle: {name}\nprofile_rev: 1\nsuite: []\nlimits: {{wall_minutes: 5, case_minutes: 5, reproduce_attempts: 1, recoveries: 1}}\nai: {{mode: "off"}}\nmcp: {{report_sharing: "summary", share_media: false}}\nlaunch: {{hello_seconds: 20, args: ["--save", "{{save}}", "--kind", "{kind}"]}}\n'
    )


async def play(seconds=55, only="", side=33) -> list[dict]:
    root = Path(tempfile.mkdtemp(prefix="owl-bench-"))
    "--where" in sys.argv and print(root)
    os.environ |= {
        "REPROOWL_HOME": str(root / "home"),
        "REPROOWL_GAMES": str(root / "games"),
        "REPROOWL_UI": str(root / "none"),
    }
    from conftest import Service
    from reproowl.core import room
    from reproowl.scheduler import jobs

    room._free, room._pressure = lambda path: 100, lambda: 1
    jobs.Runner.side_by_side = side  # these games are tiny
    wanted = [(k, b, f"{k}-{b}") for k, b in PLANTED] + [
        (k, "", f"{k}-clean{n}") for k in KINDS if k not in ("crashy", "world") for n in range(CLEAN)
    ]
    wanted = [w for w in wanted if not only or any(w[2].startswith(o) for o in only.split(","))]
    for w in wanted:
        project(root, *w)
    s = await Service(root).up()
    try:
        runs = {}
        for kind, bug, name in wanted:
            s.store.insert(
                "builds",
                id=name,
                project=name,
                command=[sys.executable, str(HERE / "fixtures/arcade.py")],
                args=[],
                fault=bug,
                commit_id="",
                created="2026-01-01T00:00:00+07:00",
            )
            runs[name] = s.runner.start(
                name,
                name,
                "test",
                options={"wish": "", "checks": ["ui", "perf"], "devices": [], "seconds": seconds, "changed": []},
            )["run_id"]
        result = []
        for kind, bug, name in wanted:
            r = await s.finish(runs[name], 600)
            attempt = next((a for tries in r["attempts"].values() for a in tries), {})
            found = [
                {"title": i["title"], "sure": i["verdict"] == "FAIL", "severity": i["severity"]} for i in r["found"]
            ]
            word, needs = PLANTED.get((kind, bug), ("", False))
            hit = [f for f in found if bug and word and word.lower() in f["title"].lower()]
            result.append(
                {
                    "game": kind,
                    "bug": bug,
                    "needs_ai": needs,
                    "hit": bool(hit),
                    "sure": any(f["sure"] for f in hit),
                    "extra": [f for f in found if f not in hit],
                    "status": r["status"],
                    "reason": r["reason"] or attempt.get("reason") or "",
                    "moves": sum(m.get("moves", 0) for m in (attempt.get("data") or {}).get("missions") or []),
                }
            )
        return result
    finally:
        await s.down()


def show(result: list[dict]) -> str:
    planted, clean = [r for r in result if r["bug"] and not r["needs_ai"]], [r for r in result if not r["bug"]]
    lines = [
        f"{r['game']:8} {r['bug'] or 'clean':10} {'BẮT ĐƯỢC' if r['hit'] else 'cần AI' if r['needs_ai'] else 'sạch' if not r['bug'] else 'SÓT':9} {r['moves']:3} lần bấm  {r['status'] if r['status'] != 'COMPLETED' or r['reason'] else ''} {r['reason'][:80]}"
        + "".join(f"\n{'':20} thừa: {'chắc' if f['sure'] else 'nghi'} {f['title'][:100]}" for f in r["extra"])
        for r in result
    ]
    return (
        "\n".join(lines)
        + f"\n\nBắt được {sum(r['hit'] for r in planted)}/{len(planted)} lỗi đo được, {sum(r['needs_ai'] for r in result)} lỗi khác phải hiểu luật chơi hoặc phải thắng màn (cần AI), tự gặp được {sum(r['hit'] for r in result if r['needs_ai'])}. Báo nhầm: {sum(len(r['extra']) for r in result)} trên {len(result)} lượt, riêng bản sạch {sum(len(r['extra']) for r in clean)} trên {len(clean)} lượt."
    )


if __name__ == "__main__":
    began = time.monotonic()
    out = asyncio.run(play(float(sys.argv[1]) if len(sys.argv) > 1 else 55, sys.argv[2] if len(sys.argv) > 2 else ""))
    print(show(out), f"\n{time.monotonic() - began:.0f} giây")
    if "--json" in sys.argv:
        print(json.dumps(out, ensure_ascii=False))
