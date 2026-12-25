"""Write python-packages.json: the Python packages of the Flatpak, by address and hash.

A Flatpak is built without network: each file it needs is listed beforehand.

    python3 packaging/flatpak/python_sources.py 3.13

The argument is the Python version of the runtime named in the manifest.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
# pywebview and what it needs: the versions and hashes of the other packages.
VENDOR = HERE.parent / "vendor-requirements.txt"


def vendored() -> list[dict[str, str]]:
    text = VENDOR.read_text(encoding="utf-8")
    files = []
    for name, version in re.findall(r"^(\S+)==(\S+)", text, re.MULTILINE):
        page = f"https://pypi.org/pypi/{name}/{version}/json"
        with urllib.request.urlopen(page, timeout=30) as answer:
            known = json.load(answer)["urls"]
        # A wheel when there is one.
        best = min(known, key=lambda file: file["packagetype"] != "bdist_wheel")
        if best["digests"]["sha256"] not in text:
            raise SystemExit(f"{best['filename']} does not have the hash of {VENDOR.name}")
        files.append({"url": best["url"], "sha256": best["digests"]["sha256"]})
    return files


def resolved(python: str) -> list[dict[str, str]]:
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.json"
        platforms = [f"--platform=manylinux_2_{n}_x86_64" for n in (17, 28, 34)]
        subprocess.run(  # noqa: S603
            [
                *(sys.executable, "-m", "pip", "install", "--quiet", "--dry-run"),
                *("--ignore-installed", "--target", folder, "--report", str(report)),
                *("--python-version", python, "--implementation", "cp"),
                *(*platforms, "--platform=manylinux2014_x86_64"),
                *("--only-binary=:all:", "-r", str(HERE / "requirements.in")),
            ],
            check=True,
        )
        found = json.loads(report.read_text(encoding="utf-8"))["install"]
    files = [item["download_info"] for item in found]
    return [{"url": f["url"], "sha256": f["archive_info"]["hashes"]["sha256"]} for f in files]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    files = [*resolved(sys.argv[1]), *vendored()]
    files.sort(key=lambda file: file["url"].rsplit("/", 1)[1].lower())
    module = {
        "name": "python-packages",
        "buildsystem": "simple",
        "build-commands": [
            "pip3 install --no-index --no-deps --no-build-isolation --ignore-installed"
            " --prefix=/app *.whl *.tar.gz"
        ],
        "sources": [{"type": "file", **file} for file in files],
    }
    text = json.dumps(module, indent=2) + "\n"
    (HERE / "python-packages.json").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
