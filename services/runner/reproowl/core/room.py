"""
Whether this machine has room for one more game. macOS puts swap on the internal disk whatever disk the project is on,
so memory that runs out shows up there first, and takes every other program down with it.
"""

import shutil
import subprocess
import sys
from pathlib import Path

from reproowl import paths

GB = 1 << 30
START, KEEP, BUILD = 6, 3, 10  # GB free on the internal disk: to start, to go on, to build
CRITICAL = 4


def _free(path: Path) -> float:
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free / GB


def _pressure() -> int:
    """macOS's own word for it: 1 fine, 2 getting tight, 4 critical."""
    if sys.platform != "darwin":
        return 1
    try:
        return int(
            subprocess.run(
                ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True, text=True, timeout=5
            ).stdout
        )
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return 1


def short(need: float = START) -> str:
    """What is missing, in words, or nothing."""
    inside = _free(Path.home())
    if inside < need:
        return f"Ổ trong của máy chỉ còn {inside:.1f} GB, cần ít nhất {need} GB. Tắt bớt ứng dụng nặng hoặc dọn ổ rồi chạy lại."
    if _free(paths.home()) < 2:
        return "Ổ chứa ReproOwl còn dưới 2 GB."
    if _pressure() >= CRITICAL:
        return "Máy đang thiếu RAM nặng. Tắt bớt ứng dụng rồi chạy lại."
    return ""
