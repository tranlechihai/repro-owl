"""An Android phone of our own, simulated by Google's emulator. It lies in the workspace, is opened for a test and turned off when it rests."""

import asyncio
import contextlib
import os
import subprocess
from pathlib import Path

from reproowl import paths
from reproowl.core.profile import BadProfile
from reproowl.targets import bundle

NAME, PORT = "ReproOwl", 5580
SERIAL = f"emulator-{PORT}"
IMAGE = "system-images;android-35;google_apis;arm64-v8a"
BOOT, REST = 240, 90  # seconds: to start for the first time, and to wait for the next try
PHONE = {
    "AvdId": NAME,
    "avd.ini.displayname": NAME,
    "abi.type": "arm64-v8a",
    "hw.cpu.arch": "arm64",
    "hw.cpu.ncore": 4,
    "hw.ramSize": "3072M",
    "hw.lcd.width": 1080,
    "hw.lcd.height": 2400,
    "hw.lcd.density": 420,
    "hw.gpu.enabled": "yes",
    "hw.gpu.mode": "host",
    "hw.keyboard": "yes",
    "hw.mainKeys": "no",
    "hw.sdCard": "no",
    "disk.dataPartition.size": "6G",
    "image.sysdir.1": IMAGE.replace(";", "/") + "/",
    "tag.id": "google_apis",
}
QUIET = (  # what Android lays over a game the first time, and what would change the picture by itself
    "settings put secure immersive_mode_confirmations confirmed",
    "settings put global package_verifier_enable 0",
    "settings put global heads_up_notifications_enabled 0",
    "settings put system screen_off_timeout 1800000",
    "svc power stayon true",
)
open_now: dict = {}  # the process, and the timer that turns it off


def sdk() -> Path:
    return paths.home() / "tools/android-sdk"


def installed() -> bool:
    return (sdk() / "emulator/emulator").exists() and (sdk() / IMAGE.replace(";", "/") / "system.img").exists()


def install():
    """Fetches the emulator and one Android: 2 GB to load, about 7 GB on the disk once it was opened. Google's licence is shown and asked by its own installer."""
    manager = bundle._tool("sdkmanager")
    if not manager:
        raise BadProfile("Chưa có bộ cài của Android. Cài Android Build Support trong Unity Hub hoặc Android Studio.")
    java = Path(manager).parents[4] / "OpenJDK"  # Unity brings its own
    env = {**os.environ, **({"JAVA_HOME": str(java)} if java.is_dir() else {})}
    parts = ["emulator", IMAGE, *([] if bundle._tool("adb") else ["platform-tools"])]
    parts += [] if bundle._tool("aapt2") else ["build-tools;36.0.0"]
    if subprocess.run([manager, f"--sdk_root={sdk()}", *parts], env=env).returncode or not installed():
        raise BadProfile("Chưa cài được máy ảo Android, xem lỗi ở trên")


def _describe() -> Path:
    """The phone itself is two small text files; its memory grows next to them when it starts."""
    home = paths.home() / "tools/android-avd"
    folder = home / f"{NAME}.avd"
    folder.mkdir(parents=True, exist_ok=True)
    (home / f"{NAME}.ini").write_text(f"avd.ini.encoding=UTF-8\npath={folder}\ntarget=android-35\n")
    (folder / "config.ini").write_text("".join(f"{k}={v}\n" for k, v in PHONE.items()))
    return home


async def _adb(*command, timeout=20.0) -> str:
    p = await asyncio.create_subprocess_exec(
        bundle._tool("adb"),
        "-s",
        SERIAL,
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        return (await asyncio.wait_for(p.communicate(), timeout))[0].decode("utf-8", "replace").strip()
    except asyncio.TimeoutError:
        return ""
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()


async def boot() -> str:
    """Opens the phone, or takes the one that is still on. "" when it is there, otherwise why not."""
    if timer := open_now.pop("timer", None):
        timer.cancel()
    if await _adb("shell", "getprop", "sys.boot_completed") == "1":
        return ""
    env = {
        **os.environ,
        "ANDROID_AVD_HOME": str(_describe()),
        "ANDROID_SDK_ROOT": str(sdk()),
        "ANDROID_HOME": str(sdk()),
    }
    with open(paths.home() / "tools/android-emulator.log", "wb") as log:
        p = open_now["process"] = await asyncio.create_subprocess_exec(
            str(sdk() / "emulator/emulator"),
            *("-avd", NAME, "-port", str(PORT), "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot"),
            *("-no-metrics", "-gpu", "host"),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=log,
            stderr=log,
        )
    until = asyncio.get_running_loop().time() + BOOT
    while asyncio.get_running_loop().time() < until and p.returncode is None:
        if await _adb("shell", "getprop", "sys.boot_completed") == "1":
            await _adb("shell", "; ".join(QUIET))
            return ""
        await asyncio.sleep(1)
    await cool()
    return "Máy ảo Android không mở được, xem workspace/tools/android-emulator.log"


def rest():
    """Stays on for a while, in case it is wanted again."""
    if timer := open_now.pop("timer", None):
        timer.cancel()

    async def later():
        await asyncio.sleep(REST)
        await cool()

    open_now["timer"] = asyncio.get_running_loop().create_task(later())


async def cool():
    """Turns it off: it keeps some three gigabytes of memory."""
    if (timer := open_now.pop("timer", None)) and timer is not asyncio.current_task():
        timer.cancel()
    if (p := open_now.pop("process", None)) is None or p.returncode is not None:
        return
    await _adb("emu", "kill")
    with contextlib.suppress(ProcessLookupError):
        try:
            await asyncio.wait_for(p.wait(), 20)
        except asyncio.TimeoutError:
            p.kill()
            await p.wait()
