"""
What a finished build says about itself, without running it: an APK or AAB, an IPA, or an iOS .app.
Name, version, engine, how it is held, what a store would refuse, and the words inside it, from which the AI works out what game this is.
"""

import json
import plistlib
import re
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from reproowl import paths
from reproowl.core.profile import BadProfile

KINDS = (".apk", ".aab", ".ipa", ".app", ".xcarchive")
TARGET_API, API_SINCE = 36, "31/8/2026"  # https://developer.android.com/google/play/requirements/target-sdk
ENGINES = {
    "libunity.so": "Unity",
    "libUE4.so": "Unreal",
    "libUnreal.so": "Unreal",
    "libgodot_android.so": "Godot",
    "libcocos.so": "Cocos",
    "libcocos2dcpp.so": "Cocos",
    "libflutter.so": "Flutter",
}
METADATA = "Managed/Metadata/global-metadata.dat"
RISKY = {
    "READ_CONTACTS": "danh bạ",
    "ACCESS_FINE_LOCATION": "vị trí chính xác",
    "RECORD_AUDIO": "micro",
    "CAMERA": "máy ảnh",
    "READ_SMS": "tin nhắn",
    "READ_PHONE_STATE": "thông tin điện thoại",
    "MANAGE_EXTERNAL_STORAGE": "toàn bộ bộ nhớ",
    "QUERY_ALL_PACKAGES": "danh sách app khác",
    "SYSTEM_ALERT_WINDOW": "vẽ đè lên app khác",
}
PROSE = re.compile(r"^[A-Z0-9][\w'’%!?.,:+/&() -]{2,70}$")
CODE = re.compile(
    r"https?:|\.(cs|dll|so|png|asset|shader)\b|::|->|\{|\}|[a-z][A-Z]|_|\\|\bnull\b|[Ee]xception|[Ii]nvalid|[Cc]annot|[Ff]ailed to|[Uu]nsupported|[Uu]nable|[Aa]rgument|[Uu]nexpected|[Bb]uffer|[Tt]hread|[Ss]tream|[Aa]rray|[Pp]ointer|[Ii]nstance|\b(must|should|does not|is not|was not|has been|already)\b"
)


def _tool(name: str) -> str | None:
    """An Android build tool, wherever Unity or Android Studio left it."""
    if found := shutil.which(name):
        return found
    for root in (
        paths.home() / "tools/android-sdk",
        Path.home() / "Library/Android/sdk",
        *Path("/Applications/Unity/Hub/Editor").glob("*/PlaybackEngines/AndroidPlayer/SDK"),
    ):
        hits = sorted(
            [
                *root.glob(f"build-tools/*/{name}"),
                *root.glob(f"platform-tools/{name}"),
                *root.glob(f"cmdline-tools/*/bin/{name}"),
            ]
        )
        if hits:
            return str(hits[-1])
    return None


def problem(check: str, title: str, what: str, severity: str, need: str) -> dict:
    return {"check": check, "title": title, "what": what, "severity": severity, "need": need}


def read(path: str) -> dict:
    """{platform, id, name, version, engine, landscape, size, words, scenes, problems}"""
    file = Path(path).expanduser()
    if not file.is_absolute() or not file.exists() or file.suffix.lower() not in KINDS:
        raise BadProfile("Cần đường dẫn tới file .apk, .ipa, .xcarchive hoặc thư mục .app")
    if file.suffix.lower() == ".xcarchive":
        file = next(iter(sorted((file / "Products/Applications").glob("*.app"))), None)
        if not file:
            raise BadProfile("Trong Archive này không có app iOS")
    b = _android(file) if file.suffix.lower() in (".apk", ".aab") else _ios(file)
    if not re.fullmatch(r"[A-Za-z][\w.-]*", b["id"]) or not re.fullmatch(
        r"[\w.$]*", b["activity"]
    ):  # both end up in commands on the phone
        raise BadProfile("Tên gói trong file không hợp lệ")
    return {**b, "path": str(file)}


def nearby(most=12) -> list[dict]:
    """The newest build of each game that Xcode or Unity left on this Mac, so that nobody has to look for a path."""
    said = subprocess.run(
        ["defaults", "read", "com.apple.dt.Xcode", "IDECustomDistributionArchivesLocation"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    found = {}
    for root in dict.fromkeys(Path(r).resolve() for r in (said, Path.home() / "Library/Developer/Xcode/Archives") if r):
        for app in root.glob("*/*.xcarchive/Products/Applications/*.app"):
            try:
                info, at = plistlib.loads((app / "Info.plist").read_bytes()), app.parents[2].stat().st_mtime
            except (OSError, ValueError, plistlib.InvalidFileException):
                continue
            key = ("ios", info.get("CFBundleIdentifier"))
            if key not in found or found[key]["at"] < at:
                found[key] = {
                    "path": str(app.parents[2]),
                    "platform": "ios",
                    "name": info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem,
                    "version": f"{info.get('CFBundleShortVersionString', '')} ({info.get('CFBundleVersion', '')})",
                    "at": at,
                }
    return sorted(found.values(), key=lambda f: -f["at"])[:most]


# ---------------------------------------------------------------- what is in the game's own data


def words(data: bytes) -> dict:
    """{"said": texts written in the code, "names": the game's own names}, from the table every Unity IL2CPP build carries."""
    if len(data) < 64 or struct.unpack_from("<I", data)[0] != 0xFAB11BAF:
        return {"said": [], "names": []}
    head = struct.unpack_from("<12i", data, 8)
    try:
        if head[2] == head[0] + head[1]:  # offset and size
            (lo, ls), (do, ds), (so, ss) = head[0:2], head[2:4], head[4:6]
        else:  # offset, size and count
            (lo, ls, n), (do, ds, _), (so, ss, _) = head[0:3], head[3:6], head[6:9]
            if n and ls // n == 4:
                at = [*struct.unpack_from(f"<{n}i", data, lo), ds]
                said = [data[do + a : do + b] for a, b in zip(at, at[1:]) if 0 <= a <= b <= ds]
                return _sift(said, data[so : so + ss])
        said = [
            data[do + at : do + at + size]
            for size, at in struct.iter_unpack("<ii", data[lo : lo + ls - ls % 8])
            if 0 <= at and 0 < size < 400 and at + size <= ds
        ]
    except struct.error:
        return {"said": [], "names": []}
    return _sift(said, data[so : so + ss])


def _sift(said: list[bytes], names: bytes) -> dict:
    texts = dict.fromkeys(
        t.strip()
        for t in (s.decode("utf-8", "replace") for s in said)
        if PROSE.match(t.strip()) and not CODE.search(t) and sum(c.isalpha() for c in t) > len(t) * 0.6
    )
    own, inside = {}, False
    for raw in names.split(
        b"\0"
    ):  # names lie in the order the libraries were built in; the game's own code follows its library's name
        name = raw.decode("utf-8", "replace")
        if name.endswith(".dll") or name in ("Assembly-CSharp",):
            inside = name.startswith("Assembly-CSharp")
        elif inside and re.match(r"^[A-Z][A-Za-z0-9]{4,40}$", name) and not name.isupper():
            own[name] = 1
    # Libraries talk in sentences and format codes, a game's buttons shout or stay short: those first.
    loud = sorted(
        texts,
        key=lambda t: (
            -(
                3 * (t.isupper() and len(t) > 3)
                + 2 * t.endswith("!")
                + (" " in t)
                + (len(t) < 28)
                - 2 * t.endswith((".", ":"))
            )
        ),
    )
    telling = sorted(
        own,
        key=lambda n: (
            -bool(
                re.search(
                    r"(Manager|Controller|System|Data|Config|Level|Player|Enemy|Boss|Weapon|Score|Coin|Shop|Quest|Spawner|State|Mode|Skin|Power|Ability|Card|Board|Tile|Grid|Wave|Mission|Inventory)",
                    n,
                )
            )
        ),
    )
    return {"said": loud[:200], "names": telling[:260]}


LIBRARY = re.compile(
    rb"^T[@#A-Za-z{]?[^ ]*,|,[A-Z&]?[,_]|\b(?:STRING|OCSP|CRL|ASN|X\.?509|X9|SSL|TLS|SHA|RSA|DSA|ECDSA|HMAC|AES|DER|PEM|PKCS|OID|HTTP|URI|DNS|UTF|UTC|MIME|S/MIME|Netscape|[Cc]ertificate|[Cc]ipher|[Kk]ey ID|Info Access|Constraints|Mutex|mutex|malloc|thread|nullptr|assert)\b|::|%[a-z@0-9]|[a-z][A-Z].*[a-z][A-Z]"
)  # what the libraries inside a program say, never a game


def _bare(exe: bytes) -> dict:
    """Texts of a game made without Unity: whatever reads like a button or a sentence in its program."""
    said = [m[0] for m in re.finditer(rb"(?<=\0)[A-Z][ -~]{3,70}(?=\0)", exe[: 80 << 20])]
    said = [s for s in said if not LIBRARY.search(s)]
    return {**_sift(said, b""), "names": []} if len(said) < 60000 else {"said": [], "names": []}


def _scenes(data: bytes) -> list[str]:
    return list(
        dict.fromkeys(
            Path(m.decode("utf-8", "replace")).stem for m in re.findall(rb"Assets/[ -~]{1,120}?\.unity", data)
        )
    )[:60]


def _unity(data: bytes) -> str:
    m = re.search(rb"\b(20\d\d|6000)\.\d+\.\d+[abf]\d+", data[:4000])
    return m[0].decode() if m else ""


# ---------------------------------------------------------------- Android


def _android(file: Path) -> dict:
    if file.suffix.lower() == ".aab":
        raise BadProfile("File .aab là gói để nộp lên Google Play, điện thoại không cài thẳng được. Hãy đưa file .apk.")
    try:
        z = zipfile.ZipFile(file)
    except zipfile.BadZipFile:
        raise BadProfile("File APK hỏng, không mở được")
    with z:
        names = {i.filename: i for i in z.infolist()}
        get = lambda n: z.read(n) if n in names and names[n].file_size < 64 << 20 else b""
        said = words(get("assets/bin/Data/" + METADATA))
        scenes = _scenes(get("assets/bin/Data/globalgamemanagers") or get("assets/bin/Data/data.unity3d")[: 1 << 20])
        version = _unity(get("assets/bin/Data/globalgamemanagers") or get("assets/bin/Data/data.unity3d"))
        native = [n for n in names if n.startswith("lib/") and n.endswith(".so")]
        uneven = [n.split("/")[-1] for n in native if n.startswith("lib/arm64-v8a/") and _page(z, n) < 16384]
    tool = _tool("aapt2")
    if not tool:
        raise BadProfile("Máy chưa có công cụ đọc APK. Cài Android Build Support trong Unity Hub hoặc Android Studio.")
    out = subprocess.run([tool, "dump", "badging", str(file)], capture_output=True, text=True, timeout=60).stdout
    one = lambda rx, or_="": (re.search(rx, out) or [None, or_])[1]
    abis, target = {n.split("/")[1] for n in native}, int(one(r"targetSdkVersion:'(\d+)'", "0"))
    engine = next((e for so, e in ENGINES.items() if any(n.endswith("/" + so) for n in native)), "")
    found = []
    if "application-debuggable" in out:
        found.append(
            problem(
                "debuggable",
                "Bản build đang bật debug",
                "gói có cờ debuggable, Google Play sẽ từ chối và ai cũng soi được bên trong game",
                "P1",
                "Tắt Development Build trước khi phát hành",
            )
        )
    if target and target < TARGET_API:
        found.append(
            problem(
                "target",
                f"Nhắm API {target}, Google Play đòi {TARGET_API}",
                f"từ {API_SINCE}, app mới và bản cập nhật phải nhắm API {TARGET_API} trở lên",
                "P1",
                f"Target API Level = {TARGET_API}",
            )
        )
    if native and "arm64-v8a" not in abis:
        found.append(
            problem(
                "abi",
                "Thiếu bản 64-bit",
                "chỉ có " + ", ".join(sorted(abis)),
                "P1",
                "Bật ARM64 trong Target Architectures",
            )
        )
    if uneven:
        found.append(
            problem(
                "page",
                "Chưa hỗ trợ bộ nhớ trang 16 KB",
                ", ".join(uneven[:5]),
                "P2",
                "Thư viện 64-bit căn theo 16 KB; từ 1/2/2027 bản cập nhật không đạt sẽ không phát hành được",
            )
        )
    if asks := [v for k, v in RISKY.items() if f"android.permission.{k}'" in out]:
        found.append(
            problem("permission", "Xin quyền nhạy cảm", ", ".join(asks), "P3", "Chỉ xin quyền game thật sự dùng")
        )
    return {
        "platform": "android",
        "id": one(r"package: name='([^']+)'"),
        "name": one(r"application-label(?:-[\w-]+)?:'([^']+)'") or one(r"application: label='([^']+)'") or file.stem,
        "version": one(r"versionName='([^']*)'"),
        "engine": f"{engine} {version}".strip(),
        "min": one(r"(?:minSdkVersion|sdkVersion):'(\d+)'"),
        "target": str(target or ""),
        "activity": one(r"launchable-activity: name='([^']+)'"),
        "landscape": "screen.landscape" in out,
        "size": file.stat().st_size,
        "words": said["said"],
        "names": said["names"],
        "scenes": scenes,
        "problems": found,
    }


def _page(z: zipfile.ZipFile, name: str) -> int:
    """How the library's parts are lined up in memory."""
    with z.open(name) as f:
        head = f.read(64)
        if head[:5] != b"\x7fELF\x02":
            return 1 << 16
        start, size, count = struct.unpack_from("<Q", head, 32)[0], *struct.unpack_from("<HH", head, 54)
        table = f.read(max(0, start - 64) + size * count)[max(0, start - 64) :]
    return min(
        (
            struct.unpack_from("<Q", table, i * size + 48)[0]
            for i in range(count)
            if struct.unpack_from("<I", table, i * size)[0] == 1
        ),
        default=1 << 16,
    )


# ---------------------------------------------------------------- iOS


def _ios(file: Path) -> dict:
    if file.is_dir():
        get = lambda n: (file / n).read_bytes() if (file / n).is_file() else b""
        size = sum(f.stat().st_size for f in file.rglob("*") if f.is_file())
        inside = {f.name for f in file.iterdir()} | {f.name for f in (file / "Frameworks").glob("*")}
    else:
        try:
            z = zipfile.ZipFile(file)
        except zipfile.BadZipFile:
            raise BadProfile("File IPA hỏng, không mở được")
        top = next((m[0] for n in z.namelist() if (m := re.match(r"Payload/[^/]+\.app/", n))), None)
        if not top:
            raise BadProfile("Trong file IPA không có app")
        get = lambda n: z.read(top + n) if top + n in z.namelist() else b""
        size, inside = (
            file.stat().st_size,
            {n[len(top) :].split("/")[0] for n in z.namelist() if n.startswith(top)}
            | {n.split("/")[-2] for n in z.namelist() if n.endswith(".framework/")},
        )
    info = plistlib.loads(get("Info.plist") or b"<plist><dict/></plist>")
    if not info.get("CFBundleExecutable"):
        raise BadProfile("Không đọc được Info.plist của app")
    exe = get(info["CFBundleExecutable"])
    if _locked(exe):
        raise BadProfile(
            "Đây là bản tải từ App Store, đã bị Apple mã hoá nên không chạy thử được. Hãy đưa bản xuất từ Xcode (Development hoặc Ad Hoc)."
        )
    said = words(get("Data/" + METADATA))
    if not said["said"]:
        said = _bare(exe)
    ways = info.get("UISupportedInterfaceOrientations") or []
    simulated, found = "iPhoneSimulator" in (info.get("CFBundleSupportedPlatforms") or []), []
    for key, name in (
        ("NSCameraUsageDescription", "máy ảnh"),
        ("NSMicrophoneUsageDescription", "micro"),
        ("NSUserTrackingUsageDescription", "theo dõi quảng cáo"),
        ("NSLocationWhenInUseUsageDescription", "vị trí"),
    ):
        if key in info and len(str(info[key]).strip()) < 12:
            found.append(
                problem(
                    "permission",
                    "Câu xin quyền quá sơ sài",
                    f"{name}: “{info[key]}”",
                    "P2",
                    "Nói rõ game dùng quyền này làm gì, Apple hay từ chối vì lỗi này",
                )
            )
    if (info.get("NSAppTransportSecurity") or {}).get("NSAllowsArbitraryLoads"):
        found.append(
            problem(
                "http",
                "Cho phép kết nối không mã hoá",
                "NSAllowsArbitraryLoads đang bật",
                "P3",
                "Chỉ mở cho tên miền thật sự cần",
            )
        )
    if 2 not in (info.get("UIDeviceFamily") or [1]):
        found.append(
            problem(
                "ipad",
                "Không có bản cho iPad",
                "UIDeviceFamily chỉ có iPhone, trên iPad sẽ chạy trong khung nhỏ",
                "P3",
                "Thêm iPad nếu muốn phủ máy tính bảng",
            )
        )
    return {
        "platform": "ios",
        "id": info.get("CFBundleIdentifier", ""),
        "name": info.get("CFBundleDisplayName") or info.get("CFBundleName") or file.stem,
        "version": info.get("CFBundleShortVersionString", ""),
        "engine": f"Unity {_unity(get('Data/globalgamemanagers') or get('Data/data.unity3d'))}".strip()
        if "Data" in inside or "UnityFramework.framework" in inside
        else "Godot"
        if any(i.endswith(".pck") for i in inside)
        else "",
        "min": info.get("MinimumOSVersion", ""),
        "target": info.get("DTPlatformVersion", ""),
        "activity": "",
        "landscape": bool(ways) and all("Landscape" in w for w in ways),
        "size": size,
        "simulator": simulated,
        "words": said["said"],
        "names": said["names"],
        "scenes": _scenes(get("Data/globalgamemanagers")),
        "problems": found,
    }


def _slices(exe: bytes):
    if exe[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        wide = exe[3] == 0xBF
        for i in range(struct.unpack_from(">I", exe, 4)[0]):
            yield (
                struct.unpack_from(">Q", exe, 8 + i * 32 + 8)[0]
                if wide
                else struct.unpack_from(">I", exe, 8 + i * 20 + 8)[0]
            )
    elif exe[:4] == b"\xcf\xfa\xed\xfe":
        yield 0


def _locked(exe: bytes) -> bool:
    """Whether Apple's store has encrypted it: such a copy opens only on the phone that bought it."""
    for start in _slices(exe):
        at = start + 32
        for _ in range(struct.unpack_from("<I", exe, start + 16)[0]):
            command, size = struct.unpack_from("<II", exe, at)
            if command == 0x2C:
                return struct.unpack_from("<I", exe, at + 16)[0] != 0
            at += size
    return False


def for_simulator(source: Path, target: Path) -> Path:
    """
    A copy of an iPhone build that opens in the Simulator of a Mac with an Apple chip. The machine code is the same there; only the label that says
    which system it is for has to change, in the program and in every library, and all of it signed again. The build itself is not touched.
    """
    target.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        app = target / source.name
        shutil.copytree(source, app, symlinks=True)
    else:
        with zipfile.ZipFile(source) as z:
            for i in z.infolist():
                if (
                    not i.filename.startswith("Payload/")
                    or ".." in Path(i.filename).parts
                    or (i.external_attr >> 28) == 0o12
                ):
                    continue
                z.extract(i, target)
        app = next((target / "Payload").glob("*.app"))
    if plistlib.loads((app / "Info.plist").read_bytes()).get("CFBundleSupportedPlatforms") == ["iPhoneSimulator"]:
        return app
    for extra in (
        "PlugIns",
        "Extensions",
        "Watch",
        "AppClips",
        "SC_Info",
        "_CodeSignature",
    ):  # widgets and the like need the developer's own signature
        shutil.rmtree(app / extra, ignore_errors=True)
    for f in [f for f in app.rglob("*") if f.is_file() and not f.is_symlink()]:
        with open(f, "rb") as b:
            magic = b.read(4)
        if magic not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            continue
        if magic != b"\xcf\xfa\xed\xfe":
            _run("lipo", str(f), "-thin", "arm64", "-output", str(f))
        low = re.search(r"minos (\S+)|version (\d\S*)", _run("xcrun", "vtool", "-show-build", str(f)))
        _run(
            "xcrun",
            "vtool",
            "-set-build-version",
            "7",
            (low and (low[1] or low[2])) or "15.0",
            "18.0",
            "-replace",
            "-output",
            str(f),
            str(f),
        )
        f.chmod(0o755)
    for info in [app / "Info.plist", *app.glob("Frameworks/*.framework/Info.plist")]:
        d = plistlib.loads(info.read_bytes())
        info.write_bytes(
            plistlib.dumps(
                {**d, "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "DTPlatformName": "iphonesimulator"}
            )
        )
    for part in [*app.glob("Frameworks/*"), app]:
        _run("codesign", "-f", "-s", "-", "--timestamp=none", str(part))
    return app


def _run(*command) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=180)
    if done.returncode:
        raise BadProfile(f"Không chuyển được bản build ({command[0]}): {done.stderr.strip()[-200:]}")
    return done.stdout


def brief(b: dict) -> str:
    """The build in the few words the AI gets to work out what it is."""
    return json.dumps(
        {
            "name": b["name"],
            "engine": b["engine"],
            "held": "landscape" if b["landscape"] else "portrait or both",
            "scenes": b["scenes"][:30],
            "texts in it": b["words"][:110],
            "names in its code": b["names"][:180],
        },
        ensure_ascii=False,
    )
