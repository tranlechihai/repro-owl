"""
Attaching ReproOwl to a Unity project: one line in Packages/manifest.json, one entry in .mcp.json.
These are the only writes ReproOwl ever makes in a game's own folder, and only when somebody asks for them.
"""

import json
import os
import shlex
import tempfile
from pathlib import Path

from reproowl import paths
from reproowl.core import profile as profiles
from reproowl.core.profile import BadProfile
from reproowl.targets import games

PACKAGE = "com.reproowl.unity"
HUB = Path("~/Library/Application Support/UnityHub/projects-v1.json")


def _server() -> dict:
    return {
        "command": str(paths.ROOT / "services/runner/.venv/bin/python"),
        "args": [str(paths.ROOT / "services/mcp/server.py")],
    }


def _json(file: Path) -> dict:
    try:
        data = json.loads(file.read_text("utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise BadProfile(f"Không đọc được {file}: {e}. ReproOwl không sửa file này.") from e
    if not isinstance(data, dict):
        raise BadProfile(f"{file} không đúng dạng. ReproOwl không sửa file này.")
    return data


def _write(file: Path, data: dict):
    """Whole or not at all: Unity may read the file at any moment."""
    mode = file.stat().st_mode & 0o777 if file.exists() else 0o644
    fd, temporary = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.chmod(temporary, mode)
        os.replace(temporary, file)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def state(path: Path) -> dict:
    def has(file, group, key):
        try:
            return key in (_json(path / file).get(group) or {})
        except (BadProfile, TypeError):
            return False

    return {
        "path": str(path),
        "plugin": has("Packages/manifest.json", "dependencies", PACKAGE),
        "claude": has(".mcp.json", "mcpServers", "reproowl"),
    }


def known() -> list[dict]:
    """Unity projects on this machine: the ones ReproOwl works with, then Unity Hub's own list."""
    found = []
    for name in profiles.names():
        try:
            found.append((profiles.load(name).data.get("source") or {}).get("path"))
        except (BadProfile, TypeError, ValueError):
            continue
    try:
        found += list((json.loads(HUB.expanduser().read_text()).get("data") or {}))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return [
        state(Path(p))
        for p in dict.fromkeys(p for p in found if p)
        if (Path(p) / "ProjectSettings/ProjectVersion.txt").is_file()
    ]


def about() -> dict:
    s = _server()
    return {
        "unity_projects": known(),
        "package_json": str(paths.ROOT / "packages" / PACKAGE / "package.json"),
        "claude_command": f"claude mcp add --scope project reproowl -- {shlex.join([s['command'], *s['args']])}",
    }


def apply(path: str, what: str) -> dict:
    source = Path(games.inspect(path)["path"])
    if what in ("plugin", "unplug"):
        file = source / "Packages/manifest.json"
        data = _json(file)
        packages = data.setdefault("dependencies", {})
        if what == "plugin":
            packages[PACKAGE] = f"file:{paths.ROOT / 'packages' / PACKAGE}"
        else:
            packages.pop(PACKAGE, None)
    elif what == "claude":
        file = source / ".mcp.json"
        data = _json(file)
        data.setdefault("mcpServers", {})["reproowl"] = _server()
    else:
        raise BadProfile(f"Không có việc cài đặt nào tên {what}")
    _write(file, data)
    return state(source)
