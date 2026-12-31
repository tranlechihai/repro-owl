"""summary.json for machines and MCP, report.md for people. Both say what did not run as plainly as what did."""

import json
from pathlib import Path

from reproowl.core.store import Store, run_name
from reproowl.play.engine import SYSTEM_RULES

SURE = {"low": "thấp", "medium": "vừa", "high": "cao"}
WORD = {"PASS": "Đạt", "FAIL": "Lỗi", "REVIEW": "Cần xem lại", "BLOCKED": "Bị chặn", "SKIP": "Không áp dụng"}


def cases(store: Store, number: int) -> dict[str, dict]:
    """First valid attempt decides a case; repeats only say how often a problem comes back."""
    result = {}
    for a in store.all("select * from attempts where run=? order by id", number):
        entry = result.setdefault(a["case_id"], {"verdict": None, "attempts": []})
        a["data"] = json.loads(a["data"])
        a["checks"] = store.all(
            "select rule, rule_rev, step, verdict, expected, observed, shot from checks where attempt=? order by id",
            a["id"],
        )
        for c in a["checks"]:
            c["expected"], c["observed"] = json.loads(c["expected"]), json.loads(c["observed"])
        entry["attempts"].append(a)
        if a["kind"] == "first" and a["verdict"]:
            entry["verdict"], entry["reason"] = a["verdict"], a["reason"]
    return result


def issues(store: Store, number: int) -> list[dict]:
    rows = store.all(
        "select * from issues where last_run=? or first_run=? or id in (select issue from retests where run=?) order by severity, id",
        number,
        number,
        number,
    )
    for r in rows:
        for k in ("expected", "observed", "evidence"):
            r[k] = json.loads(r[k])
    return rows


def summary(store: Store, number: int) -> dict:
    run, seen = store.run(number), cases(store, number)
    build = store.one("select * from builds where id=?", run["build"]) or {}
    plan = [p[0] for p in run["plan"]]
    return {
        "project_id": run["project"],
        "build_id": run["build"],
        "commit": build.get("commit_id", ""),
        "uncommitted_files": build.get("dirty", 0),
        "simulated_fault": build.get("fault", ""),
        "run_id": run_name(number),
        "status": run["status"],
        "reason": run["reason"],
        "mode": run["mode"],
        "ai_mode": run["ai_mode"],
        "started": run["started"],
        "ended": run["ended"],
        "cases": {c: seen[c]["verdict"] for c in plan if c in seen and seen[c]["verdict"]},
        "not_run": [c for c in plan if c not in seen or not seen[c]["verdict"]],
        "blocked_why": {c: seen[c]["reason"] for c in plan if c in seen and seen[c]["verdict"] in ("BLOCKED", "SKIP")},
        "again": (
            store.one(
                "select what from issue_log where issue=? and what like 'Tái hiện: %' and data like ? order by id desc limit 1",
                run["parent_issue"],
                f'%"{run_name(number)}"%',
            )
            or {"what": ""}
        )["what"][10:],
        "issues": [
            {
                "issue_id": i["id"],
                "case": i["case_id"],
                "rule": i["rule"],
                "severity": i["severity"],
                "verdict": i["verdict"],
                "title": i["title"],
                "expected": i["expected"],
                "observed": i["observed"],
                "reproduced": i["reproduced"],
                "valid_retries": i["tried"],
                "status": i["status"],
                "evidence_ids": i["evidence"],
                **(
                    {"ai_guess": {k: guess[k] for k in ("summary", "causes", "next", "model")}}
                    if (guess := json.loads(i["ai"]) if i["ai"] else {}).get("causes")
                    else {}
                ),
            }
            for i in issues(store, number)
        ],
    }


def advice(s: dict) -> str:
    """About this run only. A fix that passed later never softens what this build did."""
    if s["mode"] == "recheck":  # one problem was looked at, nothing is said about the rest of the game
        if s.get("again"):
            return s["again"][0].upper() + s["again"][1:] + "."
        return {"FAIL": "Lỗi này vẫn còn.", "PASS": "Lỗi này không còn thấy."}.get(
            s["cases"].get("AI-RECHECK"), "Chưa tới lại được chỗ có lỗi."
        )
    here = [i for i in s["issues"] if s["cases"].get(i["case"]) in ("FAIL", "REVIEW") and i["status"] != "closed"]
    if any(i["severity"] == "P0" and i["verdict"] == "FAIL" and i["reproduced"] > 0 for i in here):
        return "Nên chặn phát hành: có lỗi P0 đã xác minh."
    if s["not_run"] or "BLOCKED" in s["cases"].values() or s["status"] != "COMPLETED":
        return "Chưa đủ bằng chứng: còn ca bị chặn hoặc chưa chạy."
    if here:
        return "Có vấn đề cần xem trước khi phát hành."
    if "FAIL" in s["cases"].values():
        return "Có ca lỗi, nhưng bạn đã đóng các vấn đề đó."
    return "Không thấy vi phạm trong các ca đã chạy. Quyết định phát hành thuộc nhóm dự án."


def ticket(issue: dict, rule: dict, replay: dict | None) -> str:
    """One issue as a page to hand over. Observations and guesses stay apart."""
    o = [
        f"# {issue['id']} · {issue['title']}",
        "",
        f"{issue['severity']}, {WORD[issue['verdict']]}. Build `{issue['build']}`, ca {issue['case_id']}, phiên {issue['last_run']}. Tái hiện {issue['reproduced']}/{issue['tried']} lượt hợp lệ.",
        "",
    ]
    if replay and replay.get("fault"):
        o += [f"⚠️ Build bật sẵn lỗi mô phỏng `{replay['fault']}`. Không phải lỗi thật của game.", ""]
    o += [
        f"**Luật {issue['rule']}** (nguồn: {rule.get('source', '')}): {rule.get('text', '')}",
        "",
        f"**Mong đợi:** `{json.dumps(issue['expected'], ensure_ascii=False)}`",
        "",
        f"**Quan sát:** `{json.dumps(issue['observed'], ensure_ascii=False)}`",
        "",
        "**Nguyên nhân:** chưa kết luận.",
        "",
    ]
    guess = issue.get("ai") or {}
    if guess.get("causes"):
        o += [f"## AI phỏng đoán ({guess.get('model', '')}, chưa kiểm chứng)", "", guess["summary"], ""]
        o += [
            f"- {c['what']} Vì: {c['because']}"
            + (f" Mở `{c['file']}`." if c["file"] else "")
            + f" (chắc chắn: {SURE[c['confidence']]})"
            for c in guess["causes"]
        ] + [""]
        o += ["Nên thử: " + " ".join(guess["next"]), ""] if guess.get("next") else []
    if replay:
        o += (
            [f"## Các bước ({replay['start']})", ""]
            + [f"{n}. `{json.dumps(s, ensure_ascii=False)}`" for n, s in enumerate(replay["steps"], 1)]
            + [""]
        )
    if issue["evidence"]:
        o += ["Bằng chứng: " + ", ".join(issue["evidence"]), ""]
    if issue["decision"]:
        o += [f"Quyết định QA: {issue['decision']}", ""]
    return "\n".join(o)


def timeline(folder: Path) -> dict:
    """events.jsonl as the review screen draws it: seconds from launch, facts only where they changed."""
    items, perf, start, facts = [], [], None, {}
    file = folder / "events.jsonl"
    for line in file.read_text("utf-8").splitlines() if file.exists() else []:
        try:
            e = json.loads(line)
        except ValueError:
            continue  # the last line of a run that was cut off
        start = start or e["at"]
        t, kind = round(e["at"] - start, 2), e["kind"]
        if kind == "state":
            now_ = {**(e.get("facts") or {}), "scene": e.get("scene")}
            changed = {k: v for k, v in now_.items() if facts.get(k) != v}
            facts = now_
            if changed:
                items.append({"t": t, "kind": kind, "rev": e["rev"], "changed": changed})
        elif kind == "perf":
            perf.append({"t": t, **{k: e.get(k) for k in ("p50", "p95", "p99", "max", "memory_mb")}})
        elif kind != "ack":
            items.append({"t": t, **{k: v for k, v in e.items() if k != "at"}})
    shots = sorted(f.name for f in folder.iterdir() if f.suffix == ".png") if folder.is_dir() else []
    return {"items": items, "perf": perf, "shots": shots}


def write(store: Store, number: int, folder: Path, profile) -> dict:
    s = summary(store, number)
    s["advice"] = advice(s)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), "utf-8")
    run, seen = store.run(number), cases(store, number)
    rules = {**SYSTEM_RULES, **profile.rules}
    o = [
        f"# ReproOwl · {s['run_id']} · {s['build_id']}",
        "",
        f"**{s['advice']}**",
        "",
        f"- Trạng thái phiên: {s['status']}{' (' + s['reason'] + ')' if s['reason'] else ''}",
        f"- Chế độ: {s['mode']}, AI: {s['ai_mode']}, hồ sơ bản {run['profile_rev']}",
        f"- Commit: `{s['commit'][:12] or 'không rõ'}`"
        + (f", kèm {s['uncommitted_files']} file chưa commit" if s["uncommitted_files"] else ""),
        f"- Bắt đầu {s['started']}, kết thúc {s['ended']}",
    ]
    if s["simulated_fault"]:
        o.append(
            f"- ⚠️ Build này **bật sẵn lỗi mô phỏng** `{s['simulated_fault']}` để kiểm tra chính ReproOwl. Không phải lỗi thật của game."
        )
    o += ["", "## Kết quả từng ca", "", "| Ca | Kết quả | Vì sao chọn | Ghi chú |", "| --- | --- | --- | --- |"]
    for case, why in run["plan"]:
        v = seen.get(case, {}).get("verdict")
        title = run["goal"].get("goal") or (profile.cases[case].title if case in profile.cases else "")
        o.append(
            f"| {case} · {title} | {WORD.get(v, 'Chưa chạy')} | {why} | {(seen.get(case, {}).get('reason') or '').replace('|', '/')} |"
        )
    if s["issues"]:
        o += ["", "## Vấn đề"]
    for i in s["issues"]:
        o += [
            "",
            f"### {i['issue_id']} · {i['title']}",
            "",
            f"{i['severity']}, {WORD[i['verdict']]}, trạng thái: {i['status']}. Tái hiện {i['reproduced']}/{i['valid_retries']} lượt chạy lại hợp lệ.",
            "",
            f"- Luật {i['rule']}: {rules.get(i['rule'], {}).get('text', '')}",
            f"- Mong đợi: `{json.dumps(i['expected'], ensure_ascii=False)}`",
            f"- Quan sát: `{json.dumps(i['observed'], ensure_ascii=False)}`",
            "- Nguyên nhân: chưa kết luận.",
        ]
    o += ["", "## Các bước và luật đã kiểm"]
    for case, entry in seen.items():
        for a in entry["attempts"]:
            o += ["", f"### {case}, lượt {a['n']} ({a['kind']}): {WORD.get(a['verdict'], 'dang dở')}", ""]
            o += [
                f"- Bước {c['step']}, {c['rule']}: **{WORD[c['verdict']]}**. {rules.get(c['rule'], {}).get('text', '')}"
                + (f" Ảnh: `{Path(a['folder']).name}/{c['shot']}`" if c["shot"] else "")
                for c in a["checks"]
            ] or ["- Không có luật nào được kiểm."]
            p = a["data"].get("perf")
            if p:
                o.append(
                    f"- Frame time (kèm chi phí quan sát): p50 {p['p50']} ms, p95 {p['p95']} ms, p99 {p['p99']} ms. RAM {p['memory_mb'][0]} → {p['memory_mb'][1]} MB."
                )
    (folder / "report.md").write_text("\n".join(o) + "\n", "utf-8")
    return s
