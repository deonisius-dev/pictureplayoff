#!/usr/bin/env python3
"""Build the PicturePlayoff installers.

    python installers/build.py              every installer this computer can build
    python installers/build.py windows      dist/PicturePlayoff-<version>-Windows-Setup.exe
    python installers/build.py macos        dist/PicturePlayoff-<version>-macOS.pkg

Each installer carries its own Python, so the computer it's installed on needs nothing else: the
CPython of python-build-standalone, the packages in requirements.txt and the pictureplayoff package.
The Windows installer builds on any computer with NSIS's makensis (macOS, Linux or Windows); the Mac
one needs a Mac. Run it with the project's .venv Python (it needs pip and Pillow). Downloads are
cached in build/cache. installers/README.md explains how it all fits together.
"""

from __future__ import annotations

import argparse
import datetime
import filecmp
import hashlib
import json
import os
import plistlib
import re
import shlex
import shutil
import ssl
import string
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import windows_program

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "installers"
BUILD = ROOT / "build" / "installers"
CACHE = ROOT / "build" / "cache"
DIST = ROOT / "dist"
ICON = ROOT / "pictureplayoff" / "static" / "img" / "icon-512.png"
LOCALES = ROOT / "pictureplayoff" / "static" / "locales"

APP = "PicturePlayoff"
# macOS recognizes an installed copy (and so an update) by these. Never change them.
BUNDLE_ID = "org.pictureplayoff.PicturePlayoff"
PKG_ID = "org.pictureplayoff.PicturePlayoff.pkg"
MACOS_MINIMUM = "11.0"

# The Python inside the installers comes from python-build-standalone:
# https://github.com/astral-sh/python-build-standalone/releases. To move to a newer one, change the
# release and version and paste each archive's SHA-256 from the release's SHA256SUMS file.
PYTHON_RELEASE = "20261110"
PYTHON_VERSION = "3.13.18"
PYTHON_SHA256 = {
    "x86_64-pc-windows-msvc": "2e0fed09d48989f64c9305da9ff2d37a41c0d13ab2aa6283405b2b620dfbf805",
    "aarch64-apple-darwin": "7a2384641584ab9984221fcb0fc9265df465922af71be71410529e2a9c3f0540",
    "x86_64-apple-darwin": "d27d59a722db9f69926eb6d9564071247221f45a04da920ea7f3001c97e32f9b",
}
PY = ".".join(PYTHON_VERSION.split(".")[:2])  # 3.13
NSIS_MINIMUM = (3, 12)  # it fixed the last known way (CVE-2026-42171) to misuse an installer run as an administrator
ABI = "cp" + PY.replace(".", "")  # cp313


@dataclass(frozen=True)
class Target:
    triple: str  # python-build-standalone's name for the platform
    wheel_platform: str  # pip's --platform
    markers: dict[str, str] = field(hash=False)  # how "; sys_platform == ..." conditions see it


WINDOWS = Target("x86_64-pc-windows-msvc", "win_amd64",
                 {"os_name": "nt", "sys_platform": "win32", "platform_system": "Windows", "platform_machine": "AMD64"})
MAC_ARM = Target("aarch64-apple-darwin", "macosx_11_0_arm64",
                 {"os_name": "posix", "sys_platform": "darwin", "platform_system": "Darwin", "platform_machine": "arm64"})
MAC_INTEL = Target("x86_64-apple-darwin", "macosx_11_0_x86_64",
                   {"os_name": "posix", "sys_platform": "darwin", "platform_system": "Darwin", "platform_machine": "x86_64"})

# Parts of Python the game never uses: IDLE, pip, headers and test modules. The Windows copy keeps the Tk toolkit,
# which draws the game's window (pictureplayoff/desktop.py), without its demos, time zones and add-ons. The Mac app
# has a window of its own.
TRIM = {
    "windows": [
        "include", "libs", "Scripts",
        "Lib/idlelib", "Lib/turtledemo", "Lib/turtle.py", "Lib/ensurepip", "Lib/site-packages/*",
        "DLLs/_test*.pyd", "DLLs/_ctypes_test.pyd",
        "tcl/*.lib", "tcl/nmake", "tcl/dde*", "tcl/reg*", "tcl/tix*",
        "tcl/tcl8.6/tzdata", "tcl/tcl8.6/msgs", "tcl/tk8.6/demos", "tcl/tk8.6/images",
    ],
    "macos": [
        "include", "share", "lib/pkgconfig", "lib/libpython*.dylib",
        "lib/itcl*", "lib/tcl*", "lib/tk*", "lib/thread*", "lib/libtcl*", "lib/libtk*",
        f"lib/python{PY}/idlelib", f"lib/python{PY}/tkinter", f"lib/python{PY}/turtledemo", f"lib/python{PY}/turtle.py",
        f"lib/python{PY}/ensurepip", f"lib/python{PY}/config-{PY}-*", f"lib/python{PY}/lib-dynload/_tkinter*",
        f"lib/python{PY}/site-packages/*", "bin/idle3*", "bin/pip*", "bin/pydoc3*", "bin/python3*-config",
    ],
}

MACHO_MAGIC = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce"}


# ===================================================================== helpers
def say(message: str) -> None:
    print(f"==> {message}", flush=True)


def fail(message: str) -> None:
    sys.exit(f"\nerror: {message}")


def run(*command: object, quiet: bool = False, env: dict[str, str] | None = None,
        cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run a tool; ``quiet`` keeps its output to itself unless it fails."""
    args = [str(part) for part in command]
    result = subprocess.run(args, capture_output=quiet, text=True, cwd=cwd,
                            env=None if env is None else {**os.environ, **env})
    if result.returncode:
        if quiet:
            print(result.stdout + result.stderr, file=sys.stderr)
        fail(f"{Path(args[0]).name} failed (exit code {result.returncode}): {' '.join(args)}")
    return result


def clean(folder: Path) -> Path:
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    return folder


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_version() -> str:
    text = (ROOT / "pictureplayoff" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "([^"]+)"', text, re.MULTILINE)
    if not match:
        fail("pictureplayoff/__init__.py has no __version__.")
    version = match.group(1)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fail(f"Installers need a plain version number like 1.2.0, not {version!r}.")
    return version


def homepage() -> str:
    """The game's page on GitHub, from config.RELEASES_REPOSITORY ("" when a fork has none)."""
    text = (ROOT / "pictureplayoff" / "config.py").read_text(encoding="utf-8")
    match = re.search(r'^RELEASES_REPOSITORY = "([^"]*)"', text, re.MULTILINE)
    return f"https://github.com/{match.group(1)}" if match and match.group(1) else ""


def render(template: Path, destination: Path, **values: str) -> None:
    """Copy a text file, filling in ${NAME} placeholders."""
    text = string.Template(template.read_text(encoding="utf-8")).substitute(values)
    destination.write_text(text, encoding="utf-8")


def pillow():
    try:
        from PIL import Image
    except ImportError:
        fail("The build needs Pillow: run it with the project's .venv Python, or `pip install pillow`.")
    return Image


# ====================================================================== python
def _https_context() -> ssl.SSLContext:
    try:  # certifi comes with requests; some Python installs on macOS have no certificates of their own
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def download_python(target: Target) -> Path:
    name = f"cpython-{PYTHON_VERSION}+{PYTHON_RELEASE}-{target.triple}-install_only_stripped.tar.gz"
    archive = CACHE / name
    expected = PYTHON_SHA256[target.triple]
    if archive.is_file() and sha256(archive) == expected:
        return archive
    url = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
           f"{PYTHON_RELEASE}/{urllib.parse.quote(name)}")
    say(f"Downloading Python {PYTHON_VERSION} for {target.triple}")
    CACHE.mkdir(parents=True, exist_ok=True)
    partial = archive.with_name(name + ".part")
    with urllib.request.urlopen(url, timeout=120, context=_https_context()) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out)
    actual = sha256(partial)
    if actual != expected:
        partial.unlink()
        fail(f"{name} has the wrong checksum ({actual}, expected {expected}).")
    partial.replace(archive)
    return archive


def unpack_python(target: Target, folder: Path) -> Path:
    """A fresh copy of python-build-standalone's Python, minus the parts the game doesn't need."""
    archive = download_python(target)
    clean(folder)
    with tarfile.open(archive) as tar:
        try:
            tar.extractall(folder, filter="data")
        except TypeError:  # a Python from before extraction filters
            tar.extractall(folder)  # noqa: S202 - our own checksummed download
    root = folder / "python"
    for pattern in TRIM["windows" if target is WINDOWS else "macos"]:
        for path in root.glob(pattern):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    return root


# ===================================================================== packages
def _packaging_tools():
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
    except ImportError:  # pip carries its own copy
        from pip._vendor.packaging.requirements import Requirement
        from pip._vendor.packaging.utils import canonicalize_name
    return Requirement, canonicalize_name


def installed_packages(site_packages: Path) -> dict[str, tuple[str, Path]]:
    """{normalized name: (version, dist-info folder)}"""
    _, canonical = _packaging_tools()
    found = {}
    for info in site_packages.glob("*.dist-info"):
        name, _, version = info.name[: -len(".dist-info")].partition("-")
        found[canonical(name)] = (version, info)
    return found


def missing_requirements(site_packages: Path, target: Target) -> list[str]:
    """Requirements that only apply on the target's platform. pip decides conditions such as
    ``; sys_platform == "win32"`` for the computer it runs on, so a cross-build can miss them."""
    Requirement, canonical = _packaging_tools()
    environment = {"implementation_name": "cpython", "platform_python_implementation": "CPython",
                   "python_version": PY, "python_full_version": PYTHON_VERSION, "extra": "", **target.markers}
    installed = installed_packages(site_packages)
    missing = set()
    for _, info in installed.values():
        headers = (info / "METADATA").read_text(encoding="utf-8", errors="replace").split("\n\n", 1)[0]
        for line in headers.splitlines():
            if not line.startswith("Requires-Dist:"):
                continue
            requirement = Requirement(line.split(":", 1)[1].strip())
            if requirement.marker is not None and not requirement.marker.evaluate(environment):
                continue
            if canonical(requirement.name) not in installed:
                missing.add(f"{requirement.name}{requirement.specifier}")
    return sorted(missing)


def install_packages(target: Target, site_packages: Path, constraints: Path | None) -> None:
    say(f"Installing the packages from requirements.txt for {target.triple}")
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--quiet",
           "--no-compile", "--target", site_packages, "--platform", target.wheel_platform, "--python-version", PY,
           "--implementation", "cp", "--abi", ABI, "--only-binary=:all:"]
    if constraints:
        pip += ["--constraint", constraints]
    run(*pip, "--requirement", ROOT / "requirements.txt")
    for _ in range(3):
        missing = missing_requirements(site_packages, target)
        if not missing:
            break
        say(f"Adding what only {target.triple} needs: {', '.join(missing)}")
        run(*pip, "--upgrade", *missing)
    else:
        fail(f"Could not install everything the packages need on {target.triple}: {missing}")
    # Command-line launchers pip wrote for this build computer; the game doesn't use them.
    shutil.rmtree(site_packages / "bin", ignore_errors=True)


def pin_versions(site_packages: Path, destination: Path) -> Path:
    lines = [f"{name}=={version}" for name, (version, _) in sorted(installed_packages(site_packages).items())]
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return destination


# ========================================================================== app
def add_app(app_folder: Path, site_packages: Path, platform_name: str, version: str) -> None:
    """Copy the pictureplayoff package next to Python and point Python at it."""
    package = app_folder / "pictureplayoff"
    shutil.copytree(ROOT / "pictureplayoff", package,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "build-info.json"))
    # Tells the app it was installed: its data then lives in the user's own folder (see config.py).
    info = {"platform": platform_name, "version": version, "python": PYTHON_VERSION,
            "built": datetime.date.today().isoformat()}
    (package / "build-info.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    relative = os.path.relpath(app_folder, site_packages).replace(os.sep, "/")
    (site_packages / "pictureplayoff-app.pth").write_text(relative + "\n", encoding="utf-8")


def square_icon(size: int, margin: float = 0.0):
    """The game's icon at ``size`` pixels; ``margin`` leaves room around it, as macOS icons do."""
    image = pillow()
    source = image.open(ICON).convert("RGBA")
    inner = round(size * (1 - 2 * margin))
    canvas = image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(source.resize((inner, inner), image.Resampling.LANCZOS), ((size - inner) // 2,) * 2)
    return canvas


# ====================================================================== windows
def windows_art(stage: Path, art: Path) -> None:
    image = pillow()
    square_icon(256).save(stage / "PicturePlayoff.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    # The tall picture on the installer's first and last page (164 x 314, twice that for sharp high-DPI screens).
    banner = image.new("RGB", (328, 628), (11, 26, 69))
    logo = square_icon(184)
    banner.paste(logo, (72, 150), logo)
    banner.paste((255, 184, 28), (0, 616, 328, 628))
    banner.save(art / "wizard.bmp")


def make_windows_program(source: Path, destination: Path, version: str) -> None:
    """PicturePlayoff.exe, which the shortcuts start: Python's own program with the game's name and icon."""
    try:
        windows_program.make_program(source, destination, square_icon, version, {
            "CompanyName": APP, "FileDescription": APP, "FileVersion": version, "InternalName": APP,
            "LegalCopyright": f"MIT License. Runs on Python {PYTHON_VERSION}, © Python Software Foundation.",
            "OriginalFilename": destination.name, "ProductName": APP, "ProductVersion": version,
        })
    except ValueError as error:  # a newer Python whose program is laid out differently
        fail(f"{destination.name} can't be made from {source.name}: {error}.")
    source.unlink()


def build_windows(version: str) -> Path:
    makensis = shutil.which("makensis")
    if not makensis:
        fail("The Windows installer needs NSIS: `brew install makensis` on a Mac, `sudo apt install nsis` on "
             "Linux, or the installer from https://nsis.sourceforge.io on Windows.")
    found = run(makensis, "-VERSION", quiet=True).stdout.strip()  # like v3.13
    numbers = re.match(r"v(\d+)\.(\d+)", found)
    if not numbers or tuple(int(number) for number in numbers.groups()) < NSIS_MINIMUM:
        fail(f"The Windows installer needs NSIS {'.'.join(map(str, NSIS_MINIMUM))} or newer, and this is {found or 'an old one'}: "
             "it can run as an administrator, and older ones have security holes there. https://nsis.sourceforge.io")
    work = clean(BUILD / "windows")
    stage = work / "stage"
    python = unpack_python(WINDOWS, work / "download")
    stage.mkdir()
    python = python.rename(stage / "python")
    site_packages = python / "Lib" / "site-packages"
    install_packages(WINDOWS, site_packages, CONSTRAINTS)
    add_app(stage / "app", site_packages, "windows", version)
    program = python / f"{APP}.exe"
    make_windows_program(python / "pythonw.exe", program, version)
    shutil.copy2(ROOT / "LICENSE", stage / "LICENSE.txt")
    art = work / "art"
    art.mkdir()
    windows_art(stage, art)

    DIST.mkdir(exist_ok=True)
    out = DIST / f"{APP}-{version}-Windows-Setup.exe"
    say(f"Compiling {out.name} with NSIS")
    major, minor, _ = version.split(".")
    # The installer compiles the Python files once they're copied: about as much again as they take themselves.
    compiled = sum(path.stat().st_size for path in stage.rglob("*.py")) // 1024
    defines = [f"-DVERSION={version}", f"-DVERSION_MAJOR={major}", f"-DVERSION_MINOR={minor}", f"-DSTAGE={stage}",
               f"-DART={art}", f"-DOUTFILE={out}", f"-DHOMEPAGE={homepage()}", f"-DCOMPILED_KB={compiled}"]
    sign = os.environ.get("PICTUREPLAYOFF_WINDOWS_SIGN_COMMAND", "").strip()
    if sign:  # e.g. a script that signs the file it's given; NSIS runs it on the installer and the uninstaller
        run(*shlex.split(sign), program)
        defines.append(f"-DSIGN_COMMAND={sign}")
    # makensis on macOS and Linux crashes on the Russian texts unless it runs with a UTF-8 locale.
    locale = {"LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"}
    run(makensis, "-V2", "-INPUTCHARSET", "UTF8", *defines, HERE / "windows" / "installer.nsi", env=locale)
    return out


# ======================================================================== macos
def is_macho(path: Path) -> bool:
    with path.open("rb") as handle:
        return handle.read(4) in MACHO_MAGIC


def architectures(path: Path) -> set[str]:
    return set(run("lipo", "-archs", path, quiet=True).stdout.split())


def _entries(root: Path) -> dict[str, Path]:
    found = {}
    for folder, dirs, files in os.walk(root):
        base = Path(folder)
        for name in files + [d for d in dirs if (base / d).is_symlink()]:
            path = base / name
            found[path.relative_to(root).as_posix()] = path
    return found


def merge_universal(arm: Path, intel: Path, out: Path) -> list[str]:
    """Fuse the Apple silicon and Intel copies into one: binaries become universal with lipo, and
    everything else is the same file in both. Returns the other files that differ (build settings
    and package records), where the Apple silicon copy is kept."""
    arm_entries, intel_entries = _entries(arm), _entries(intel)
    differ = []
    for relative in sorted(set(arm_entries) | set(intel_entries)):
        a, b = arm_entries.get(relative), intel_entries.get(relative)
        source = a or b
        destination = out / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_symlink():
            os.symlink(os.readlink(source), destination)
            continue
        if a and b and not filecmp.cmp(a, b, shallow=False):
            if is_macho(a) and is_macho(b) and not {"arm64", "x86_64"} <= architectures(a):
                run("lipo", "-create", a, b, "-output", destination)
                shutil.copymode(a, destination)
                continue
            differ.append(relative)
        shutil.copy2(source, destination)
    return differ


def check_universal(root: Path) -> None:
    single = [path.relative_to(root).as_posix() for path in sorted(root.rglob("*"))
              if path.is_file() and not path.is_symlink() and is_macho(path)
              and not {"arm64", "x86_64"} <= architectures(path)]
    if single:
        fail("These files only run on one kind of Mac:\n  " + "\n  ".join(single))


def mac_art(resources: Path, pkg_resources: Path, work: Path) -> None:
    iconset = work / f"{APP}.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            suffix = "@2x" if scale == 2 else ""
            # Mac icons leave a margin around the artwork (824 of 1024 pixels).
            square_icon(size * scale, margin=100 / 1024).save(iconset / f"icon_{size}x{size}{suffix}.png")
    run("iconutil", "--convert", "icns", "--output", resources / f"{APP}.icns", iconset)
    # The installer window shows the icon in its bottom-left corner, sharp on Retina screens too.
    for scale in (1, 2):
        canvas = pillow().new("RGBA", (180 * scale, 180 * scale), (0, 0, 0, 0))
        logo = square_icon(112 * scale)
        canvas.alpha_composite(logo, (24 * scale, 44 * scale))
        canvas.save(work / f"background{'@2x' if scale == 2 else ''}.png")
    run("tiffutil", "-cathidpicheck", work / "background.png", work / "background@2x.png",
        "-out", pkg_resources / "background.tiff", quiet=True)


def compile_app(destination: Path) -> None:
    """The app's program: PicturePlayoff.m, compiled for each kind of Mac the app is built for."""
    archs = ("x86_64", "arm64") if MAC_ARCH == "universal" else ("arm64",)
    run("clang", "-Os", "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-Wno-deprecated-declarations",
        f"-mmacosx-version-min={MACOS_MINIMUM}", *[flag for arch in archs for flag in ("-arch", arch)],
        "-framework", "Cocoa", "-framework", "CoreImage", "-o", destination, HERE / "macos" / f"{APP}.m", quiet=True)


def mac_texts() -> list[str]:
    """The texts in the app's window and menus: every T(@"...") in PicturePlayoff.m."""
    source = (HERE / "macos" / f"{APP}.m").read_text(encoding="utf-8")
    return sorted(set(re.findall(r'(?<!\w)T\(@"((?:[^"\\]|\\.)*)"\)', source)))


def translate_app(resources: Path) -> None:
    """The app speaks the game's languages, from the game's own language files: macOS picks the one the Mac is in."""
    asks = plistlib.loads((HERE / "macos" / "Info.plist").read_bytes())["NSLocalNetworkUsageDescription"]
    for path in [None, *sorted(LOCALES.glob("*.json"))]:
        words: dict[str, str] = {}
        if path is not None:
            for section in json.loads(path.read_text(encoding="utf-8")).values():
                words.update({key: text for key, text in section.items() if isinstance(text, str)})
        code = path.stem if path is not None else "en"
        folder = resources / f"{'zh-Hans' if code == 'zh' else code}.lproj"
        folder.mkdir()

        def line(key: str, text: str) -> str:
            return f"{json.dumps(key, ensure_ascii=False)} = {json.dumps(text, ensure_ascii=False)};\n"

        texts = [line(text, words.get(text) or text.split("|", 1)[-1]) for text in mac_texts()]
        (folder / "Localizable.strings").write_text("".join(texts), encoding="utf-8")
        (folder / "InfoPlist.strings").write_text(line("NSLocalNetworkUsageDescription", words.get(asks) or asks), encoding="utf-8")


def sign_app(app: Path, identity: str) -> None:
    say("Signing the app")
    entitlements = HERE / "macos" / "entitlements.plist"
    sign = ["codesign", "--force", "--timestamp", "--options", "runtime", "--entitlements", entitlements, "--sign", identity]
    inner = [path for path in app.rglob("*") if path.is_file() and not path.is_symlink() and is_macho(path)]
    for path in sorted(inner, key=lambda p: len(p.parts), reverse=True):  # the innermost code first
        run(*sign, path)
    run(*sign, app)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", app, quiet=True)


def notarize(package: Path, profile: str) -> None:
    """Have Apple's notary service check the package, staple its ticket on, and ask Gatekeeper about it."""
    say("Notarizing with Apple (this takes a few minutes)")
    submit = subprocess.run(["xcrun", "notarytool", "submit", str(package), "--keychain-profile", profile, "--wait"],
                            capture_output=True, text=True)
    print(submit.stdout + submit.stderr, flush=True)
    ids = re.findall(r"^\s*id: (\S+)", submit.stdout, re.MULTILINE)
    statuses = re.findall(r"^\s*status: (.+)$", submit.stdout, re.MULTILINE)
    status = statuses[-1].strip() if statuses else None
    if submit.returncode or (status and status != "Accepted"):
        if ids:  # Apple's log names each file it refused, and why
            log = subprocess.run(["xcrun", "notarytool", "log", ids[0], "--keychain-profile", profile],
                                 capture_output=True, text=True)
            print(log.stdout + log.stderr, file=sys.stderr, flush=True)
        fail(f"Apple's notary service didn't accept the package (status: {status or 'unknown'}).")
    run("xcrun", "stapler", "staple", package, quiet=True)
    # The check Gatekeeper makes when someone opens the downloaded package.
    run("spctl", "--assess", "--type", "install", "--verbose", package, quiet=True)


def forget_builder(package: Path, parts: Path) -> None:
    """Take the builder's account name, often their own name, out of an unsigned package. Apple's tools note who owned
    each part, so the same parts are packed again with only their names, types and permissions."""
    clean(parts)
    run("xar", "-x", "-f", package, "-C", parts)
    package.unlink()
    # Stored as they are: the big part is compressed already, and macOS can't read it compressed twice.
    run("xar", "-c", "-f", package, "--distribution", "--compression", "none",
        *sorted(part.name for part in parts.iterdir()), cwd=parts)


def build_macos(version: str) -> Path:
    if sys.platform != "darwin":
        fail("The Mac installer can only be built on a Mac.")
    for tool in ("clang", "lipo", "pkgbuild", "productbuild", "xar", "iconutil", "tiffutil"):
        if not shutil.which(tool):
            fail(f"{tool} is missing: install Xcode's command line tools with `xcode-select --install`.")
    work = clean(BUILD / "macos")
    trees = {}
    constraints = CONSTRAINTS
    # Intel first: packages are dropping Intel Macs, so it has the fewest choices. Apple silicon then
    # gets exactly the same versions, and the two copies can be fused into one universal app.
    for target in (MAC_INTEL, MAC_ARM) if MAC_ARCH == "universal" else (MAC_ARM,):
        root = unpack_python(target, work / target.triple)
        site_packages = root / "lib" / f"python{PY}" / "site-packages"
        install_packages(target, site_packages, constraints)
        constraints = pin_versions(site_packages, work / f"versions-{target.triple}.txt")
        trees[target] = root

    app = work / "root" / f"{APP}.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    python = resources / "python"
    if MAC_ARCH == "universal":
        say("Making one universal app for Apple silicon and Intel Macs")
        differ = merge_universal(trees[MAC_ARM], trees[MAC_INTEL], python)
        if differ:
            print(f"    kept the Apple silicon copy of {len(differ)} settings and package records", flush=True)
        check_universal(python)
    else:
        python.parent.mkdir(parents=True)
        trees[MAC_ARM].rename(python)
    add_app(resources / "app", python / "lib" / f"python{PY}" / "site-packages", "macos", version)
    say("Compiling Python files ahead of time")
    # Compiled files remember where their source was. -s and -p make that the installed app's folder: not this
    # computer's, whose path often has its owner's name in it.
    run(python / "bin" / "python3", "-I", "-m", "compileall", "-q", "-f", "-j", "0", "--invalidation-mode", "unchecked-hash",
        "-s", app.parent, "-p", "/Applications", python / "lib", resources / "app")

    (contents / "MacOS").mkdir()
    render(HERE / "macos" / "Info.plist", contents / "Info.plist", VERSION=version, BUNDLE_ID=BUNDLE_ID,
           MACOS_MINIMUM=MACOS_MINIMUM, GUIDE_URL=homepage() and f"{homepage()}/blob/main/docs/GUIDE.md")
    (contents / "PkgInfo").write_text("APPL????", encoding="ascii")
    compile_app(contents / "MacOS" / APP)
    translate_app(resources)
    # A script can't carry a code signature, so macOS counts it as a resource: it lives in Resources.
    in_terminal = resources / "start-server"
    shutil.copy2(HERE / "macos" / "start-server.sh", in_terminal)
    in_terminal.chmod(0o755)
    shutil.copy2(ROOT / "LICENSE", resources / "LICENSE.txt")
    pkg_resources = work / "pkg-resources"
    shutil.copytree(HERE / "macos" / "resources", pkg_resources)
    for language in pkg_resources.glob("*.lproj"):
        shutil.copy2(ROOT / "LICENSE", language / "license.txt")
    mac_art(resources, pkg_resources, work)

    identity = os.environ.get("PICTUREPLAYOFF_MACOS_APP_IDENTITY", "").strip()
    if identity:
        sign_app(app, identity)

    say("Packing the installer")
    component_plist = work / "component.plist"
    run("pkgbuild", "--analyze", "--root", app.parent, component_plist, quiet=True)
    bundles = plistlib.loads(component_plist.read_bytes())
    for bundle in bundles:
        # Install exactly into /Applications (never "update" a stray copy found elsewhere on the Mac),
        # and allow going back to an older version.
        bundle.update(BundleIsRelocatable=False, BundleIsVersionChecked=False,
                      BundleHasStrictIdentifier=True, BundleOverwriteAction="upgrade")
    component_plist.write_bytes(plistlib.dumps(bundles))
    component = work / f"{APP}-app.pkg"
    run("pkgbuild", "--root", app.parent, "--component-plist", component_plist, "--identifier", PKG_ID,
        "--version", version, "--install-location", "/Applications", "--min-os-version", MACOS_MINIMUM,
        "--compression", "latest", component, quiet=True)
    distribution = work / "distribution.xml"
    render(HERE / "macos" / "distribution.xml", distribution, VERSION=version, PKG_ID=PKG_ID, BUNDLE_ID=BUNDLE_ID,
           COMPONENT=component.name, MACOS_MINIMUM=MACOS_MINIMUM)
    DIST.mkdir(exist_ok=True)
    out = DIST / f"{APP}-{version}-macOS.pkg"
    signing = os.environ.get("PICTUREPLAYOFF_MACOS_INSTALLER_IDENTITY", "").strip()
    run("productbuild", *(["--sign", signing] if signing else []), "--distribution", distribution,
        "--resources", pkg_resources, "--package-path", work, out, quiet=True)
    if signing:
        run("pkgutil", "--check-signature", out)  # shows the certificate chain, which must reach Apple's root
    else:
        forget_builder(out, work / "parts")  # packing a signed one again would break its signature
    notary = os.environ.get("PICTUREPLAYOFF_MACOS_NOTARY_PROFILE", "").strip()
    if notary:
        notarize(out, notary)
    return out


# ========================================================================= main
CONSTRAINTS: Path | None = None
MAC_ARCH = "universal"


def write_checksums(version: str) -> Path:
    files = sorted(path for path in DIST.glob(f"{APP}-{version}-*") if not path.name.endswith("SHA256SUMS.txt"))
    sums = DIST / f"{APP}-{version}-SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(path)}  {path.name}\n" for path in files), encoding="utf-8")
    return sums


def main(argv: list[str] | None = None) -> None:
    global CONSTRAINTS, MAC_ARCH
    parser = argparse.ArgumentParser(description="Build the PicturePlayoff installers into dist/.")
    parser.add_argument("targets", nargs="*", metavar="windows|macos",
                        help="which installers to build (default: every one this computer can build)")
    parser.add_argument("--constraint", type=Path,
                        help="a pip constraints file that pins package versions, for a repeatable build")
    parser.add_argument("--mac-arch", choices=["universal", "arm64"], default="universal",
                        help="universal (Apple silicon and Intel, the default) or arm64 (Apple silicon only)")
    args = parser.parse_args(argv)
    unknown = sorted(set(args.targets) - {"windows", "macos"})
    if unknown:
        parser.error(f"unknown installer: {', '.join(unknown)} (choose windows or macos)")
    targets = args.targets
    if not targets:
        targets = ["macos"] if sys.platform == "darwin" else []
        if shutil.which("makensis"):
            targets.append("windows")
        else:
            print("Skipping the Windows installer: NSIS's makensis is not installed.", flush=True)
        if not targets:
            fail("Nothing to build here: install NSIS for the Windows installer (the Mac one needs a Mac).")
    CONSTRAINTS = args.constraint.resolve() if args.constraint else None
    MAC_ARCH = args.mac_arch

    version = read_version()
    built = []
    for target in dict.fromkeys(targets):
        built.append(build_windows(version) if target == "windows" else build_macos(version))
    sums = write_checksums(version)
    print("\nBuilt:", flush=True)
    for path in [*built, sums]:
        print(f"  {path.relative_to(ROOT)}  ({path.stat().st_size / 1e6:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
