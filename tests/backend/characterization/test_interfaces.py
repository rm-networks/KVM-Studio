"""Characterization: the schemas of the HTTP API and the command line options."""

from __future__ import annotations

import json
from pathlib import Path

from kvmstudio import __version__
from kvmstudio.app import create_app
from kvmstudio.backend.linux.connection import LibvirtConnection
from kvmstudio.cli import build_parser
from kvmstudio.config import Config, LibvirtSettings

from .recorder import compare, same_environment


def test_openapi_schema(frontend_dir: Path) -> None:
    same_environment()
    conn = LibvirtConnection("test:///default")
    try:
        app = create_app(
            Config(libvirt=LibvirtSettings(uri="test:///default")),
            conn,
            "t",
            mode="web",
            frontend_dir=frontend_dir,
        )
        schema = json.dumps(app.openapi(), sort_keys=True, indent=1, ensure_ascii=False)
    finally:
        conn.close()
    compare("openapi.json", schema.replace(__version__, "<VERSION>") + "\n")


def test_command_line() -> None:
    # The options themselves, not argparse's layout, which changes with Python.
    lines = []
    for action in build_parser()._actions:
        lines.append(
            f"{' '.join(action.option_strings) or action.dest}"
            f" | dest={action.dest} | nargs={action.nargs} | choices={action.choices}"
            f" | default={action.default!r} | help={action.help}"
        )
    compare("cli.txt", "\n".join(lines).replace(__version__, "<VERSION>") + "\n")
