"""reproowl up | down | status | game add | game build | learn | goal | run | report | stop | issues | retest | ai | build add"""

import argparse
import getpass
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

from reproowl import paths
from reproowl.core import profile as profiles
from reproowl.core.store import LIVE, Store, now
from reproowl.scheduler.jobs import checksum
from reproowl.server.app import PORT

BASE = f"http://127.0.0.1:{PORT}"


def call(method, path, **kw):
    try:
        r = httpx.request(method, BASE + path, timeout=240, **kw)
    except httpx.ConnectError:
        sys.exit("Dịch vụ chưa chạy. Dùng: reproowl up")
    if r.status_code >= 400:
        sys.exit(r.json().get("detail", r.text))
    return r.text if path.endswith("/report") else r.json()


def alive():
    try:
        return httpx.get(BASE + "/api/health", timeout=2).json()
    except (httpx.HTTPError, ValueError):
        return None


def serve(_):
    from reproowl.server.app import server

    paths.home().mkdir(parents=True, exist_ok=True)
    (paths.home() / "service.pid").write_text(str(os.getpid()))
    server(PORT).run()


def up(_):
    if alive():
        return print(f"Đang chạy: {BASE}")
    paths.home().mkdir(parents=True, exist_ok=True)
    log = open(paths.home() / "service.log", "ab")
    # Its own session: closing the terminal or VS Code does not take it along.
    subprocess.Popen(
        [sys.executable, "-m", "reproowl.cli", "serve"],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(60):
        time.sleep(0.25)
        if alive():
            return print(f"Đã chạy: {BASE}")
    sys.exit(f"Dịch vụ không lên. Xem {paths.home() / 'service.log'}")


def down(_):
    if not alive():
        return print("Dịch vụ không chạy")
    pid = int((paths.home() / "service.pid").read_text())
    os.kill(pid, signal.SIGTERM)
    for _ in range(200):  # a running game is closed and its report written first
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return print("Đã dừng")
        time.sleep(0.15)
    sys.exit(f"Dịch vụ (pid {pid}) vẫn đang đóng game. Thử lại sau ít giây.")


def build_add(a):
    p = profiles.load(a.project)
    app = Path(a.path).resolve()
    if app.suffix == ".app":
        exe = next((app / "Contents/MacOS").iterdir(), None)
        command = [str(exe)] if exe else sys.exit("App không có file thực thi")
    else:
        command = [str(app), *a.command]
    source = json.loads(Path(a.source).read_text()) if a.source else {}
    store = Store(paths.home() / "reproowl.db")
    if store.one("select id from builds where id=?", a.id):
        sys.exit(f"{a.id} đã đăng ký. Một mã chỉ dùng cho một bản, hãy chọn mã mới.")
    store.insert(
        "builds",
        id=a.id,
        project=p.id,
        command=command,
        args=[],
        fault=a.fault or "",
        commit_id=source.get("commit", ""),
        dirty=source.get("dirty_files", 0),
        checksum=checksum(command),
        note=a.note or "",
        created=now(),
    )
    print(f"Đã đăng ký {a.id}")


def show(r):
    print(f"{r['run_id']}  {r['build']}  {r['status']}  {r['reason']}")
    for c in r["cases"]:
        print(f"  {c['id']:6} {c['verdict'] or '-'}  (lượt: {c['attempts']})")


def wait(name):
    last = ""
    while True:
        r = call("GET", f"/api/runs/{name}")
        if r["step"] and r["step"] != last:
            last = r["step"]
            print("  " + last, flush=True)
        if r["status"] not in LIVE:
            show(r)
            print(r["advice"])
            return r
        time.sleep(1)


def run(a):
    got = call(
        "POST",
        "/api/runs",
        json={
            "project_id": a.project,
            "build_id": a.build,
            "mode": a.mode,
            "suite": a.cases or None,
            "limits": {"wall_minutes": a.minutes} if a.minutes else None,
            "ai_mode": a.ai,
        },
    )
    print(got["run_id"], got["status"])
    if not a.no_wait:
        r = wait(got["run_id"])
        sys.exit(0 if r["status"] == "COMPLETED" and all(c["verdict"] in ("PASS", "SKIP") for c in r["cases"]) else 1)


def retest(a):
    got = call("POST", f"/api/issues/{a.issue}/retest", json={"new_build_id": a.build})
    print(got["run_id"])
    wait(got["run_id"])


def game_add(a):
    about = call("GET", "/api/games/inspect", params={"path": str(Path(a.path).expanduser().resolve())})
    call(
        "POST",
        "/api/games",
        json={
            "path": about["path"],
            "id": a.id or about["id"],
            "title": a.title or about["title"],
            "drop": a.drop or [],
        },
    )
    print(f"Đã thêm {a.id or about['id']}. Tiếp theo: ./owl game build {a.id or about['id']}")


def game_build(a):
    call("POST", f"/api/games/{a.project}/build", json={"name": a.name or "", "note": a.note or ""})
    last = ""
    while True:
        b = call("GET", "/api/building")
        if b["step"] != last:
            last = b["step"]
            print("  " + last, flush=True)
        if b["done"]:
            sys.exit(b["error"]) if b["error"] else print(b["build"])
            return
        time.sleep(1)


def ai_do(a):
    if a.url:
        key = getpass.getpass("Khóa (bỏ trống nếu không có): ")
        call(
            "POST",
            "/api/ai/connect",
            json={"url": a.url, "key": key, "model": a.model or "", "slots": a.slots, "outside": a.outside},
        )
    s = call("GET", "/api/ai")
    print(
        f"{s['state']}: {s.get('model') or 'chưa nối AI'} {s.get('url', '')}"
        + (
            f", nhìn ảnh: {'có' if s.get('images') else 'không'}, {s.get('slots')} luồng"
            if s["state"] == "ready"
            else ""
        )
        + (f"\n{s['error']}" if s.get("error") else "")
    )


def setup_do(a):
    path = str(Path(a.path).expanduser().resolve())
    for what in ["unplug"] if a.remove else ["plugin", "claude"] if a.claude else ["plugin"]:
        s = call("POST", "/api/setup", json={"path": path, "what": what})
    print(f"plugin Unity: {'đã gắn' if s['plugin'] else 'chưa'}, Claude Code: {'đã nối' if s['claude'] else 'chưa'}")


def android_do(_):
    from reproowl.targets import emulator

    try:
        emulator.installed() or emulator.install()
    except profiles.BadProfile as e:
        sys.exit(str(e))
    print("Máy Android giả lập đã sẵn sàng. App tự mở và tắt nó khi test.")


def test(a):
    got = call(
        "POST",
        "/api/test",
        json={
            "project_id": a.project,
            "wish": a.wish or "",
            "devices": a.device or [],
            "minutes": a.minutes,
            "models": a.models,
            "build_id": a.build,
        },
    )
    print(got["run_id"], got["status"])
    if not a.no_wait:
        wait(got["run_id"])


def play(a):
    got = call(
        "POST",
        "/api/runs",
        json={
            "project_id": a.project,
            "build_id": a.build,
            "mode": a.what,
            **({"goal": a.goal, "until": a.until or []} if a.what == "goal" else {}),
        },
    )
    print(got["run_id"], got["status"])
    if not a.no_wait:
        wait(got["run_id"])


def main():
    top = argparse.ArgumentParser(prog="reproowl", description=__doc__)
    sub = top.add_subparsers(dest="what", required=True)
    for name, do in (("up", up), ("down", down), ("serve", serve)):
        sub.add_parser(name).set_defaults(do=do)
    sub.add_parser("status").set_defaults(do=lambda a: [show(r) for r in call("GET", "/api/runs?limit=10")])
    sub.add_parser("issues").set_defaults(
        do=lambda a: [
            print(f"{i['id']}  {i['severity']}  {i['status']:9} {i['kind']:6} {i['title']}")
            for i in call("GET", "/api/issues")
        ]
    )
    b = sub.add_parser("build").add_subparsers(dest="action", required=True).add_parser("add")
    b.add_argument("project")
    b.add_argument("id")
    b.add_argument("path")
    b.add_argument("command", nargs="*")
    b.add_argument("--source", help="qa-source.json của bản sao")
    b.add_argument("--fault")
    b.add_argument("--note")
    b.set_defaults(do=build_add)
    r = sub.add_parser("run")
    r.add_argument("project")
    r.add_argument("build")
    r.add_argument("cases", nargs="*")
    r.add_argument("--mode", default="regression")
    r.add_argument("--minutes", type=float)
    r.add_argument("--ai")
    r.add_argument("--no-wait", action="store_true")
    r.set_defaults(do=run)
    g = sub.add_parser("game").add_subparsers(dest="action", required=True)
    n = g.add_parser("add")
    n.add_argument("path")
    n.add_argument("--id")
    n.add_argument("--title")
    n.add_argument("--drop", action="append")
    n.set_defaults(do=game_add)
    n = g.add_parser("build")
    n.add_argument("project")
    n.add_argument("name", nargs="?")
    n.add_argument("--note")
    n.set_defaults(do=game_build)
    for what in ("learn", "goal"):
        n = sub.add_parser(what)
        n.add_argument("project")
        n.add_argument("build")
        if what == "goal":
            n.add_argument("goal")
            n.add_argument("--until", action="append", help='ví dụ "level == 2"')
        n.add_argument("--no-wait", action="store_true")
        n.set_defaults(do=play)
    m = sub.add_parser("ai")
    m.add_argument("url", nargs="?", help="địa chỉ máy chủ AI của bạn, ví dụ http://192.168.1.20:8000")
    m.add_argument("--model")
    m.add_argument("--slots", type=int)
    m.add_argument("--outside", action="store_true", help="đồng ý gửi ảnh và dữ liệu game ra ngoài mạng của bạn")
    m.set_defaults(do=ai_do)
    n = sub.add_parser("setup", help="gắn plugin vào một project Unity")
    n.add_argument("path")
    n.add_argument("--claude", action="store_true", help="nối luôn Claude Code")
    n.add_argument("--remove", action="store_true", help="gỡ plugin")
    n.set_defaults(do=setup_do)
    sub.add_parser("android", help="cài một máy Android giả lập: tải 2 GB, chiếm khoảng 7 GB").set_defaults(
        do=android_do
    )
    n = sub.add_parser("test")
    n.add_argument("project", nargs="?")
    n.add_argument("--wish")
    n.add_argument("--device", action="append")
    n.add_argument("--minutes", type=float, default=8)
    n.add_argument("--models", action="store_true")
    n.add_argument("--build")
    n.add_argument("--no-wait", action="store_true")
    n.set_defaults(do=test)
    p = sub.add_parser("report")
    p.add_argument("run")
    p.set_defaults(do=lambda a: print(call("GET", f"/api/runs/{a.run}/report")))
    s = sub.add_parser("stop")
    s.add_argument("run")
    s.set_defaults(do=lambda a: print(call("POST", f"/api/runs/{a.run}/stop", json={"reason": "Dừng từ CLI"})))
    t = sub.add_parser("retest")
    t.add_argument("issue")
    t.add_argument("build")
    t.set_defaults(do=retest)
    a = top.parse_args()
    a.do(a)


if __name__ == "__main__":
    main()
