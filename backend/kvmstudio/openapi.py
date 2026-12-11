"""Print the OpenAPI schema, used to generate the typed frontend client."""

from __future__ import annotations

import json
import sys

from .app import create_app
from .backend.select import open_backend
from .config import Config, LibvirtSettings


def main() -> None:
    # The backend is never reached: building the schema does not touch the hypervisor.
    backend = open_backend(Config(libvirt=LibvirtSettings(uri="test:///default")))
    app = create_app(Config(), backend, token="", mode="web")
    json.dump(app.openapi(), sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
