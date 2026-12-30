"""Assemble the Windows version under build/windows, then its installer.

Run from the repository root after building the frontend:

    python packaging/windows/build.py               the folder, on Linux or Windows
    python packaging/windows/build.py --installer   and the .exe (Windows, Inno Setup 7)

The folder holds everything: CPython, the Python packages, QEMU and the
application. Each download is checked against the hash written here. QEMU comes
from qemu/build.sh, in build/qemu.
"""

from __future__ import annotations

import argparse
import compileall
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from py_compile import PycInvalidationMode

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DOWNLOADS = ROOT / "build" / "downloads"
STAGE = ROOT / "build" / "windows"

PYTHON = "3.14.11"
PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
# The window, and the same with a console (see launcher/launcher.c).
LAUNCHER = "KVM Studio.exe"
CONSOLE_LAUNCHER = "kvm-studio-console.exe"
NOTICES = """The code of {app} is free software under the MIT license: see LICENSE.txt. This
installer carries it together with PyQt6, which is under the GNU General Public
License, version 3: the two together are distributed under that license, see
licenses\\GPL-3.0.txt. The code of {app} taken alone stays under the MIT license.
Its sources: https://github.com/rm-networks/KVM-Studio, at the tag of this version.

This installer also carries, each under its own license:

- QEMU, under the GNU General Public License, version 2, changed to hold a
  TPM, to keep the memory of a virtual machine and to reach USB devices: see
  qemu\\COPYING and qemu\\COPYING.LIB. It includes libtpms, under a BSD license
  (qemu\\COPYING.libtpms), and libslirp, under a BSD license
  (qemu\\COPYING.libslirp). The folder qemu\\source holds the changes and the
  script that builds the programs, with the address of each source.
- The libraries QEMU loads, built by the Fedora Project, under their own
  licenses (GNU LGPL for GLib, GnuTLS, GMP, Nettle, libtasn1, libusb, gettext and
  win-iconv, Apache 2.0 for OpenSSL, BSD, MIT or similar for the others).
  qemu\\libraries.txt names their source packages, kept at
  https://koji.fedoraproject.org/.
- The UEFI firmware EDK II: see qemu\\share\\edk2-licenses.txt and
  qemu\\share\\edk2-secure-licenses.txt.
- Python {python}, under the PSF license: see python\\LICENSE.txt.
- The icons, from Breeze by the KDE community, under the GNU Lesser General
  Public License, version 3 or later: see licenses\\Breeze-icons.txt. Their
  source is frontend/src/icons.tsx in the sources of {app}.
- Qt, under the GNU Lesser General Public License, version 3. Source code:
  https://download.qt.io/.
- PyQt6, under the GNU General Public License, version 3. Source code:
  https://pypi.org/project/PyQt6/ and https://pypi.org/project/PyQt6-WebEngine/.
- The Python packages below, each with its license in
  python\\Lib\\site-packages\\<name>.dist-info.

{packages}
"""


def constant(name: str) -> str:
    init = (ROOT / "backend" / "kvmstudio" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(rf'^{name} = "(.+)"$', init, re.MULTILINE)
    if match is None:
        raise SystemExit(f"{name} not found in backend/kvmstudio/__init__.py")
    return match.group(1)


def download(url: str, algorithm: str, digest: str) -> Path:
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    path = DOWNLOADS / url.rsplit("/", 1)[-1]
    if not path.exists():
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as src, partial.open("wb") as out:  # noqa: S310
            shutil.copyfileobj(src, out)
        partial.replace(path)
    with path.open("rb") as f:
        if hashlib.file_digest(f, algorithm).hexdigest() != digest:
            path.unlink()
            raise SystemExit(f"{url}: not the expected file")
    return path


def add_python() -> Path:
    """CPython as python.org packs it for applications; its packages folder."""
    archive = download(
        f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
        "sha256",
        PYTHON_SHA256,
    )
    python = STAGE / "python"
    with zipfile.ZipFile(archive) as z:
        z.extractall(python)
    packages = python / "Lib" / "site-packages"
    packages.mkdir(parents=True)
    # Only these folders are looked in: neither the registry, nor the
    # environment, nor the current folder can add modules.
    paths = next(python.glob("python*._pth"))
    paths.write_text(f"{paths.stem}.zip\n.\nLib\\site-packages\n", encoding="ascii")
    return packages


def add_launchers(app: str, version: str) -> None:
    """The programs that carry the name and the icon of the application, beside Python.

    They replace python.exe and pythonw.exe too: the shortcuts and the scheduled task of an
    older version still name them.
    """
    source, python = HERE / "launcher", STAGE / "python"
    compiler = shutil.which("x86_64-w64-mingw32-gcc")
    resources = shutil.which("x86_64-w64-mingw32-windres")
    if sys.platform == "win32":
        compiler, resources = compiler or shutil.which("gcc"), resources or shutil.which("windres")
    if compiler is None or resources is None:
        raise SystemExit("MinGW-w64 (gcc and windres) is needed to make the launchers")
    library = next(python.glob("python3??.dll")).name
    with tempfile.TemporaryDirectory() as made:
        folder = Path(made)
        names = {
            "APP_NAME": f'L"{app}"',
            "PYTHON_DLL": f'L"{library}"',
            "VERSION": f'L"{version}"',
            "VERSION_NUMBERS": f"{version.replace('.', ',')},0",
        }
        header = "".join(f"#define {name} {value}\n" for name, value in names.items())
        (folder / "names.h").write_text(header, encoding="ascii")
        shutil.copy(source / "launcher.rc", folder)
        shutil.copy(source / "launcher.c", folder)
        shutil.copy(source / "launcher.manifest", folder)
        shutil.copy(ROOT / "frontend" / "public" / "favicon.ico", folder / "kvm-studio.ico")
        subprocess.run([resources, "launcher.rc", "launcher.o"], cwd=folder, check=True)  # noqa: S603
        for program, old, options in (
            (LAUNCHER, "pythonw.exe", ["-mwindows"]),
            (CONSOLE_LAUNCHER, "python.exe", ["-mconsole", "-DCONSOLE"]),
        ):
            command = [compiler, "-O2", "-s", "-Wall", "-Werror", "-municode", *options]
            command += ["launcher.c", "launcher.o", "-o", program]
            subprocess.run(command, cwd=folder, check=True)  # noqa: S603
            shutil.copy(folder / program, python / program)
            shutil.copy(folder / program, python / old)


def add_packages(packages: Path) -> None:
    pip = [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", "--no-compile"]
    pip += ["--require-hashes", "--disable-pip-version-check", "--target", str(packages)]
    wheels = ["--platform", "win_amd64", "--python-version", PYTHON.rpartition(".")[0]]
    wheels += ["--implementation", "cp", "--only-binary", ":all:"]
    subprocess.run([*pip, *wheels, "-r", str(HERE / "requirements.txt")], check=True)  # noqa: S603
    vendor = ROOT / "packaging" / "vendor-requirements.txt"
    subprocess.run(  # noqa: S603
        [*pip, "--upgrade", "--only-binary", "pywebview", "-r", str(vendor)], check=True
    )
    shutil.rmtree(packages / "bin", ignore_errors=True)
    # Parts for other systems, and for writing applications rather than running them.
    for unused in (
        "webview/lib/pywebview-android.jar",
        "PyQt6/Qt6/qml",
        "PyQt6/Qt6/qsci",
        "share",
        "PyQt6/bindings",
        "PyQt6/uic",
    ):
        path = packages / unused
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


def add_qemu(built: Path) -> None:
    """The output of qemu/build.sh, and what it was made from: the licence of QEMU asks for it."""
    target = STAGE / "qemu"
    if not (built / "qemu-system-x86_64.exe").is_file():
        raise SystemExit(f"Build QEMU first: packaging/windows/qemu/build.sh {built}")
    shutil.copytree(built, target)
    shutil.copytree(HERE / "qemu", target / "source")
    # Without it, QEMU reads "C:\Users\Rémi" in the regional encoding and finds nothing.
    for program in target.glob("*.exe"):
        shutil.copy(HERE / "utf-8.manifest", f"{program}.manifest")


def add_application(packages: Path) -> None:
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("Build the frontend first: cd frontend && npm ci && npm run build")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "backend" / "kvmstudio", packages / "kvmstudio", ignore=ignore)
    # The Linux backend needs libvirt and stays out.
    shutil.rmtree(packages / "kvmstudio" / "backend" / "linux")
    shutil.copytree(dist, packages / "kvmstudio" / "static")
    shutil.copy(ROOT / "frontend" / "public" / "favicon.ico", STAGE / "kvm-studio.ico")
    shutil.copy(HERE / "kvm-studio.cmd", STAGE / "kvm-studio.cmd")


def add_notices(app: str) -> None:
    pinned = []
    for source in (HERE / "requirements.txt", ROOT / "packaging" / "vendor-requirements.txt"):
        pinned += re.findall(
            r"^([\w.-]+==[\w.]+)", source.read_text(encoding="utf-8"), re.MULTILINE
        )
    text = NOTICES.format(app=app, python=PYTHON, packages="\n".join(sorted(pinned)))
    (STAGE / "NOTICES.txt").write_text(text, encoding="utf-8", newline="\r\n")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    (STAGE / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\r\n")
    shutil.copytree(ROOT / "licenses", STAGE / "licenses", dirs_exist_ok=True)


def compile_modules(packages: Path) -> None:
    """Nothing is written under Program Files at run time: the bytecode is there already.

    Only by the same version of Python; elsewhere the modules are compiled at each start.
    """
    if sys.version_info[:2] != tuple(int(n) for n in PYTHON.split(".")[:2]):
        print(f"no bytecode: not Python {PYTHON}")
        return
    compileall.compile_dir(
        packages,
        quiet=1,
        stripdir=str(STAGE),
        workers=0,
        invalidation_mode=PycInvalidationMode.UNCHECKED_HASH,
    )


def build_installer(app: str, version: str) -> None:
    # Not the first iscc of the PATH: it may be an older version.
    compiler = next(
        (str(p) for p in Path("C:/").glob("Program Files*/Inno Setup 7/ISCC.exe")),
        None,
    )
    if compiler is None:
        raise SystemExit("Inno Setup 7 is needed to make the installer")
    subprocess.run(  # noqa: S603
        [
            compiler,
            "/Qp",
            f"/DAppName={app}",
            f"/DAppVersion={version}",
            f"/DStage={STAGE}",
            f"/O{ROOT / 'dist'}",
            str(HERE / "kvm-studio.iss"),
        ],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--installer", action="store_true")
    parser.add_argument("--qemu", type=Path, default=ROOT / "build" / "qemu", help="built QEMU")
    args = parser.parse_args()
    app, version = constant("APP_NAME"), constant("__version__")
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True)
    packages = add_python()
    add_launchers(app, version)
    add_packages(packages)
    add_qemu(args.qemu)
    add_application(packages)
    add_notices(app)
    compile_modules(packages)
    size = sum(f.stat().st_size for f in STAGE.rglob("*") if f.is_file())
    print(f"{STAGE}: {size / 1e6:.0f} MB")
    if args.installer:
        build_installer(app, version)


if __name__ == "__main__":
    main()
