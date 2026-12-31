"""Run by Claude Code before it writes a file: keeps the file as it was, and refuses what must not be written.

Arguments: the folder to keep originals in, the game's folder. Uses the standard library only, because it runs on its own.
"""

import json
import shutil
import sys
from pathlib import Path

NEW = "new-files.txt"


def refuse(why: str):
    print(why, file=sys.stderr)
    sys.exit(2)


def main(kept: Path, root: Path):
    asked = json.load(sys.stdin).get("tool_input") or {}
    file = Path(asked.get("file_path") or asked.get("notebook_path") or "")
    file = (file if file.is_absolute() else root / file).resolve()
    if not file.is_relative_to(root.resolve()):
        refuse("Only files inside the game's folder may be changed.")
    inside = file.relative_to(root.resolve())
    if inside.parts[0].startswith(".") or inside.parts[0] in ("Library", "Temp", "Logs", "UserSettings"):
        refuse("This folder is not part of the game's source.")
    if file.suffix == ".unity":
        refuse("Scene files are open in the Unity Editor. Answer needs_you and say what to change in the scene.")
    kept.mkdir(parents=True, exist_ok=True)
    known = (kept / NEW).read_text("utf-8").splitlines() if (kept / NEW).exists() else []
    if (kept / inside).exists() or str(inside) in known:
        return
    if file.exists():
        (kept / inside).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, kept / inside)
    else:
        with (kept / NEW).open("a", encoding="utf-8") as f:
            f.write(f"{inside}\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
