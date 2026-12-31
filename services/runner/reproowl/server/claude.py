"""
Handing work to Claude Code in VS Code: the right window first, then the right conversation.
A conversation that is closed opens with the message typed in; one that is already open only comes to the front, so the message is on the clipboard too.
"""

import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

ROOT = Path("~/.claude/projects")
ID = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
TAIL = 200_000  # titles are repeated all along the file, so its end is enough


def sessions(project: str, limit=8) -> list[dict]:
    """The conversations Claude Code keeps for a project folder, newest first. Only their titles are read."""
    folder, found = ROOT.expanduser() / re.sub(r"[^A-Za-z0-9]", "-", project.rstrip("/")), []
    if not project or not folder.is_dir():
        return []
    files = sorted(
        (f for f in folder.glob("*.jsonl") if re.fullmatch(ID, f.stem)), key=lambda f: f.stat().st_mtime, reverse=True
    )
    for f in files[:limit]:
        titles = {}
        with f.open("rb") as h:
            h.seek(max(0, f.stat().st_size - TAIL))
            for line in h.read().decode("utf-8", "replace").splitlines():
                if '-title"' in line:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    titles[d.get("type")] = d.get("customTitle") or d.get("aiTitle")
        at = f.stat().st_mtime
        found.append(
            {
                "id": f.stem,
                "title": titles.get("custom-title") or titles.get("ai-title") or "Chưa có tên",
                "at": datetime.fromtimestamp(at).astimezone().isoformat(timespec="seconds"),
                "recent": time.time() - at < 900,
            }
        )
    return found


def link(text: str, session: str = "") -> str:
    return (
        "vscode://anthropic.claude-code/open?prompt="
        + quote(text[:6000], safe="")
        + (f"&session={session}" if session else "")
    )


def hand(project: str, text: str, session: str = "") -> bool:
    """VS Code gives a link to whichever window was used last, so the game's own window has to come forward before it."""
    if sys.platform != "darwin":
        return False
    subprocess.run(["pbcopy"], input=text.encode(), check=False)
    if project and subprocess.run(["open", "-a", "Visual Studio Code", project], capture_output=True).returncode:
        return False
    time.sleep(1.5)
    return subprocess.run(["open", link(text, session)], capture_output=True).returncode == 0
