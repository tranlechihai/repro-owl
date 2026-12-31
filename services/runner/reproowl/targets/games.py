"""
Bringing a Unity game in: a QA copy, a build, a registered build ID. The game's own folder is only ever read.
The game needs no code for ReproOwl. games/<id>/unity in the workspace, when it exists, adds what only that game can say about itself.
"""

import json
import re
import shutil
import subprocess
import unicodedata
from datetime import datetime
from pathlib import Path

import yaml

from reproowl import paths
from reproowl.core import profile as profiles
from reproowl.core import room
from reproowl.core.profile import BadProfile
from reproowl.core.store import Store, now
from reproowl.targets import bundle, device

EDITORS = Path("/Applications/Unity/Hub/Editor")
PORTRAIT = {"0", "1"}  # PlayerSettings: portrait, portrait upside down


def _say(text):
    print(text, flush=True)


def _version(source: Path) -> str:
    m = re.search(r"m_EditorVersion:\s*(\S+)", (source / "ProjectSettings/ProjectVersion.txt").read_text())
    return m[1]


def _setting(source: Path, name: str) -> str:
    m = re.search(
        rf"(?m)^  {name}: (.*)$", (source / "ProjectSettings/ProjectSettings.asset").read_text("utf-8", "replace")
    )
    return m[1].strip() if m else ""


def inspect(path: str) -> dict:
    """What a folder is, before anything is made from it."""
    source = Path(path).expanduser()
    if (
        not source.is_absolute()
        or not (source / "ProjectSettings/ProjectVersion.txt").is_file()
        or not (source / "Assets").is_dir()
    ):
        raise BadProfile("Thư mục này không phải project Unity")
    version, title = _version(source), _setting(source, "productName") or source.name
    editor = EDITORS / version / "Unity.app/Contents/MacOS/Unity"
    manifest = json.loads((source / "Packages/manifest.json").read_text())["dependencies"]
    return {
        "path": str(source),
        "title": title,
        "id": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30] or "game",
        "unity": version,
        "editor": editor.exists(),
        "portrait": _setting(source, "defaultScreenOrientation") in PORTRAIT,
        "new_input": _setting(source, "activeInputHandler") in ("1", "2"),
        "local_packages": [k for k, v in manifest.items() if str(v).startswith("file:")],
    }


def add(project: str, path: str, title: str = "", drop: list[str] | None = None, playable=True) -> Path:
    """Writes a starting profile. Rules and cases come later, from people or as drafts from the AI."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", project) or project == "ai":
        raise BadProfile("Mã game chỉ gồm chữ thường, số và gạch ngang")
    about, folder = inspect(path), paths.games() / project
    if (folder / "profile.yaml").exists():
        raise BadProfile(f"{project} đã có hồ sơ")
    if playable and not about["editor"]:
        raise BadProfile(f"Máy chưa cài Unity {about['unity']}")
    if playable and not about["new_input"]:
        raise BadProfile("Game dùng Input Manager cũ. Bật Input System (hoặc Both) rồi thử lại.")
    size = ("540", "960") if about["portrait"] else ("1280", "720")
    data = {
        "project_id": project,
        "title": title or about["title"],
        "profile_rev": 1,
        "adapter": "universal",
        "about": "",
        "suite": [],
        "limits": {"workers": 1, "wall_minutes": 20, "case_minutes": 8, "reproduce_attempts": 3, "recoveries": 1},
        "ai": {"mode": "auto"},
        "mcp": {"report_sharing": "full", "share_media": True},
        "source": {"path": about["path"], "drop_packages": drop or []},
        "watch": {},
        "launch": {
            "hello_seconds": 120,
            "fresh": True,
            "args": [
                "-logFile",
                "{folder}/player.log",
                "-screen-width",
                size[0],
                "-screen-height",
                size[1],
                "-screen-fullscreen",
                "0",
            ],
        },
    }
    (folder / "cases").mkdir(parents=True, exist_ok=True)
    (folder / "profile.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")
    (folder / "rules.yaml").write_text(
        "# approval: approved = người đã duyệt, documented = theo tài liệu game, draft = mới đề xuất (chỉ gây REVIEW)\n{}\n",
        "utf-8",
    )
    return folder


def look_at(path: str) -> dict:
    """What a finished build is, before anything is done with it."""
    b = bundle.read(path.strip().strip("'\""))
    return {
        k: b[k]
        for k in ("path", "platform", "id", "name", "version", "engine", "landscape", "size", "scenes", "problems")
    } | {"missing": device.ready(b["platform"])}


def set_source(project: str, path: str) -> dict:
    """Remembers the folder with a game's code. Nothing in that folder is touched."""
    p, folder = profiles.load(project), Path(path.strip().strip("'\"")).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise BadProfile("Không có thư mục này")
    if len(folder.parts) < 4:
        raise BadProfile("Thư mục này quá rộng. Chọn đúng thư mục code của game.")
    file = paths.games() / p.id / "profile.yaml"
    data = yaml.safe_load(file.read_text("utf-8"))
    data["source"] = {**(data.get("source") or {}), "path": str(folder)}
    file.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")
    return {"project": p.id, "path": str(folder)}


def add_bundle(store: Store, path: str, project: str = "") -> dict:
    """A finished build joins its game, or begins one. It is copied, so that building again over the same file does not change what was tested."""
    b = bundle.read(path.strip().strip("'\""))
    if not project:
        for name in profiles.names():
            try:
                if (profiles.load(name).data.get("bundle") or "") == b["id"]:
                    project = name
                    break
            except (BadProfile, TypeError, ValueError):
                continue
    if not project:
        base = (
            re.sub(
                r"[^a-z0-9]+",
                "-",
                unicodedata.normalize("NFKD", b["name"].replace("đ", "d").replace("Đ", "D"))
                .encode("ascii", "ignore")
                .decode()
                .lower(),
            ).strip("-")[:30]
            or "game"
        )
        project, n = base, 1
        while project == "ai" or (paths.games() / project).exists():
            n += 1
            project = f"{base}-{n}"
        folder = paths.games() / project
        (folder / "cases").mkdir(parents=True)
        (folder / "profile.yaml").write_text(
            yaml.safe_dump(
                {
                    "project_id": project,
                    "title": b["name"],
                    "profile_rev": 1,
                    "adapter": "touch",
                    "bundle": b["id"],
                    "about": "",
                    "suite": [],
                    "limits": {
                        "workers": 1,
                        "wall_minutes": 20,
                        "case_minutes": 8,
                        "reproduce_attempts": 3,
                        "recoveries": 1,
                    },
                    "ai": {"mode": "auto"},
                    "mcp": {"report_sharing": "full", "share_media": True},
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            "utf-8",
        )
        (folder / "rules.yaml").write_text("{}\n", "utf-8")
    n = 1
    while (
        store.one("select id from builds where id=?", f"{project}-{b['platform']}-{n}")
        or (paths.home() / project / "phone" / f"{project}-{b['platform']}-{n}").exists()
    ):
        n += 1
    name = f"{project}-{b['platform']}-{n}"
    if shutil.disk_usage(paths.home()).free < b["size"] * 3 + (2 << 30):
        raise BadProfile("Ổ đĩa không đủ chỗ để chép bản build này")
    folder = paths.home() / project / "phone" / name
    folder.mkdir(parents=True)
    try:
        source = Path(b["path"])
        app = (
            bundle.for_simulator(source, folder)
            if b["platform"] == "ios"
            else Path(shutil.copy(source, folder / f"{project}.apk"))
        )
        (folder / "about.json").write_text(json.dumps(b, ensure_ascii=False, indent=1), "utf-8")
        if app.parent != folder:
            app = app.rename(folder / app.name)
            shutil.rmtree(folder / "Payload", ignore_errors=True)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    store.insert(
        "builds",
        id=name,
        project=project,
        command=["phone", str(app)],
        args=[],
        note=f"{'iPhone và iPad' if b['platform'] == 'ios' else 'Android'}, bản {b['version']}",
        created=now(),
    )
    return {"project": project, "build": name, "missing": device.ready(b["platform"])}


def adopt(store: Store, hello: dict) -> str:
    """The profile of a project whose Editor just called. A project never seen before gets one, so nothing has to be set up twice."""
    here, found = Path(hello["path"]), None
    for name in profiles.names():
        try:
            source = (profiles.load(name).data.get("source") or {}).get("path")
        except (BadProfile, TypeError, ValueError):
            continue
        if here == paths.home() / name / "unity-qa":
            found = name
            break
        if source and Path(source) == here:
            found = found or name
    if found is None:
        base = re.sub(r"[^a-z0-9]+", "-", str(hello.get("title") or here.name).lower()).strip("-")[:30] or "game"
        found, n = base, 1
        while found == "ai" or (paths.games() / found).exists():
            n += 1
            found = f"{base}-{n}"
        add(found, str(here), str(hello.get("title") or ""), playable=False)
    b = f"{found}-editor"
    if not store.one("select id from builds where id=?", b):
        store.insert(
            "builds",
            id=b,
            project=found,
            command=["unity-editor"],
            args=[],
            note="Chạy thẳng trong Unity Editor",
            created=now(),
        )
    return found


def copy(project: str, say=_say) -> dict:
    """Makes or refreshes the QA copy: another product name and identifier, so it has saves of its own."""
    p = profiles.load(project)
    source = Path((p.data.get("source") or {}).get("path") or "")
    if not (source / "Assets").is_dir():
        raise BadProfile("Hồ sơ chưa có source.path đúng")
    target = paths.home() / project / "unity-qa"
    target.mkdir(parents=True, exist_ok=True)
    if not (target / "Library").is_dir() and (source / "Library").is_dir():
        say("Sao chép cache của Unity để build nhanh hơn")
        subprocess.run(
            [
                "rsync",
                "-a",
                "--exclude",
                "mcp-server",
                "--exclude",
                "Bee",
                "--exclude",
                "ScriptAssemblies",
                "--exclude",
                "*.lock",
                "--exclude",
                "PackageCache",
                str(source / "Library"),
                f"{target}/",
            ]
        )
    say("Sao chép game sang bản QA")
    subprocess.run(
        [
            "rsync",
            "-a",
            "--delete",
            *[str(source / d) for d in ("Assets", "Packages", "ProjectSettings")],
            f"{target}/",
        ],
        check=True,
    )
    manifest = target / "Packages/manifest.json"
    data = json.loads(manifest.read_text())
    drop = tuple((p.data.get("source") or {}).get("drop_packages") or [])
    deps = {}
    for name, where in data["dependencies"].items():
        if drop and name.startswith(drop):
            continue
        if str(where).startswith("file:") and not Path(where[5:]).is_absolute():
            where = "file:" + str((source / "Packages" / where[5:]).resolve())
        deps[name] = where
    deps["com.reproowl.unity"] = f"file:{paths.ROOT}/packages/com.reproowl.unity"
    own = paths.games() / project / "unity"
    if (own / "package.json").exists():
        deps[json.loads((own / "package.json").read_text())["name"]] = f"file:{own}"
    data["dependencies"] = deps
    manifest.write_text(json.dumps(data, indent=2))
    (target / "Packages/packages-lock.json").unlink(missing_ok=True)
    settings = target / "ProjectSettings/ProjectSettings.asset"
    text = settings.read_text("utf-8")
    title = re.sub(r"[^\w .-]", "", p.data.get("title", project)).strip()
    text = re.sub(r"(?m)^  productName: .*$", f"  productName: {title} QA", text, count=1)
    identifier = f"    Standalone: com.reproowl.{re.sub(r'[^a-z0-9]', '', project)}.qa"
    text, n = re.subn(
        r"(?m)^(  applicationIdentifier:\n(?:    .*\n)*?)    Standalone: .*$",
        lambda m: m[1] + identifier,
        text,
        count=1,
    )
    if not n:
        text = re.sub(r"(?m)^  applicationIdentifier:.*$", "  applicationIdentifier:\n" + identifier, text, count=1)
    settings.write_text(text, "utf-8")
    git = lambda *a: (
        subprocess.run(["git", "--no-optional-locks", "-C", str(source), *a], capture_output=True, text=True).stdout
    )
    about = {
        "commit": git("rev-parse", "HEAD").strip(),
        "dirty_files": len(git("status", "--porcelain").splitlines()),
        "copied_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    (target / "qa-source.json").write_text(json.dumps(about, indent=2))
    return about


def _errors(log: Path) -> str:
    lines = log.read_text("utf-8", "replace").splitlines() if log.exists() else []
    bad = list(
        dict.fromkeys(
            l.strip()
            for l in lines
            if re.search(
                r"error CS\d+|^Error building|BuildFailedException|No valid Unity Editor license|another Unity instance",
                l,
            )
        )
    )
    return "; ".join(bad[:3]) or f"xem {log}"


def build(store: Store, project: str, name: str = "", qa: bool = True, note: str = "", say=_say) -> str:
    """Refreshes the copy, builds a Player and registers it. One name, one build: nothing registered is ever overwritten."""
    from reproowl.scheduler.jobs import checksum

    p = profiles.load(project)
    if not name:
        n = 1
        while (paths.home() / project / "builds" / f"{project}-{n}").exists() or store.one(
            "select id from builds where id=?", f"{project}-{n}"
        ):
            n += 1
        name = f"{project}-{n}"
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", name)
        or store.one("select id from builds where id=?", name)
        or (paths.home() / project / "builds" / name).exists()
    ):
        raise BadProfile(f"Mã build {name} đã dùng hoặc không hợp lệ")
    if shutil.disk_usage(paths.home()).free < 8 << 30:
        raise BadProfile("Ổ đĩa còn dưới 8 GB, chưa build được")
    if missing := room.short(room.BUILD):
        raise BadProfile(missing)
    about, target = copy(project, say), paths.home() / project / "unity-qa"
    out, log = (
        paths.home() / project / "builds" / name / f"{project}.app",
        paths.home() / project / "builds" / f"{name}.log",
    )
    out.parent.mkdir(parents=True)
    unity = EDITORS / _version(target) / "Unity.app/Contents/MacOS/Unity"
    say("Unity đang build")
    done = subprocess.run(
        [
            str(unity),
            "-batchmode",
            "-quit",
            "-projectPath",
            str(target),
            "-buildTarget",
            "StandaloneOSX",
            "-executeMethod",
            "ReproOwl.Editor.QaBuild.FromCommandLine",
            "-reproowlOutput",
            str(out),
            "-reproowlQa",
            "1" if qa else "0",
            "-logFile",
            str(log),
        ],
        stdin=subprocess.DEVNULL,
    )
    exe = next((out / "Contents/MacOS").iterdir(), None) if (out / "Contents/MacOS").is_dir() else None
    # Unity sometimes ends badly after a good build, so its own words about the build count, not the exit code.
    good = log.exists() and re.search(r"(?m)^ReproOwl build .*: Succeeded, errors 0", log.read_text("utf-8", "replace"))
    if exe is None or not good:
        shutil.rmtree(out.parent, ignore_errors=True)
        raise BadProfile(f"Build hỏng (Unity trả mã {done.returncode}): " + _errors(log))
    if qa:
        store.insert(
            "builds",
            id=name,
            project=p.id,
            command=[str(exe)],
            args=[],
            fault="",
            commit_id=about["commit"],
            dirty=about["dirty_files"],
            checksum=checksum([str(exe)]),
            note=note,
            created=now(),
        )
    say(f"Xong build {name}")
    return name
