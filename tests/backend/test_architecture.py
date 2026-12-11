"""The core never reaches the hypervisor except through the backend.

Outside kvmstudio.backend.linux, no module imports libvirt or lxml, the Linux
backend itself, or the client of the privileged helper; none runs qemu-img or
virsh, and none names libvirt's own folders. The modules not moved yet are
listed below with the reason, and the list can only get shorter: a module
that no longer needs its entry makes this test fail until the entry goes.
"""

from __future__ import annotations

import ast
from pathlib import Path

import kvmstudio

PACKAGE = Path(kvmstudio.__file__).parent
BACKEND = PACKAGE / "backend" / "linux"
# The one place that chooses the backend, and so names it.
SELECTION = PACKAGE / "backend" / "select.py"

FORBIDDEN_IMPORTS = (
    "libvirt",
    "libvirt_qemu",
    "lxml",
    "kvmstudio.backend.linux",
    "kvmstudio.helper_client",
)
FORBIDDEN_WORDS = ("qemu-img", "virsh", "/var/lib/libvirt", "/etc/libvirt")

# Module (relative to the package) -> why it still reaches the hypervisor.
EXCEPTIONS: dict[str, str] = {
    "api/clone.py": "clones run as tasks of the Linux backend",
    "api/create.py": "new VMs made by the Linux backend",
    "api/display.py": "graphics and clipboard edited in the domain XML",
    "api/guest.py": "guest agent through libvirt",
    "api/hardware.py": "hardware edited by the Linux backend",
    "api/isos.py": "ISO access rights through the helper and the XML",
    "api/networks.py": "virtual networks and the helper",
    "api/options.py": "options edited by the Linux backend",
    "api/session.py": "running VMs suspended or stopped through libvirt",
    "api/setup.py": "first-run checks and default networks",
    "api/sharing.py": "host addresses read by the Linux backend",
    "api/snapshots.py": "snapshots of the Linux backend",
    "api/uninstall.py": "uninstall through the helper",
    "api/usb.py": "USB devices of the Linux backend",
    "api/vms.py": "power actions and renames through libvirt",
    "app.py": "connection, reboot hook and memory watch",
    "auth/roles.py": "libvirt errors of the guest checks",
    "check.py": "host checks of --check",
    "console/serial.py": "serial console opened through libvirt",
    "console/vnc.py": "VNC console opened through libvirt",
    "context.py": "libvirt connection for the routes not moved",
    "events.py": "domain events of libvirt",
    "guesttools/tools.py": "guest tools CD inserted through libvirt",
    "isolib/access.py": "account of QEMU read from the capabilities",
    "openapi.py": "schema built on a libvirt connection",
    "services/host_memory.py": "memory used by the VMs, from libvirt",
    "services/iso_libraries.py": "ISO libraries registered with the helper",
    "services/scan.py": "VMs found in a folder defined in libvirt",
    "services/setup.py": "libvirt group and default networks",
    "services/uninstall.py": "uninstall of libvirt objects and helper",
    "shell/backend_process.py": "libvirt connection of the window mode",
    "shell/sharing.py": "firewall port through the helper",
    "shell/web.py": "host addresses read by the Linux backend",
    "uninstall_cli.py": "command line uninstall",
}


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(PACKAGE.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imports(tree: ast.Module, module: str, is_package: bool) -> set[str]:
    found: set[str] = set()
    package = module if is_package else module.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                origin = ".".join([*base, node.module] if node.module else base)
            else:
                origin = node.module or ""
            found.add(origin)
            found.update(f"{origin}.{alias.name}" for alias in node.names)
    return found


def _words(tree: ast.Module) -> set[str]:
    texts = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    # Docstrings explain; they do not run anything.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            texts.discard(doc or "")
    return {w for w in FORBIDDEN_WORDS if any(w in t for t in texts)}


def violations() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        if path.is_relative_to(BACKEND) or path == SELECTION or "__pycache__" in path.parts:
            continue
        module = _module_name(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        bad = [
            name
            for name in sorted(_imports(tree, module, path.name == "__init__.py"))
            if any(name == f or name.startswith(f + ".") for f in FORBIDDEN_IMPORTS)
        ]
        bad += sorted(_words(tree))
        if bad:
            found[str(path.relative_to(PACKAGE))] = bad
    return found


def test_the_core_does_not_reach_the_hypervisor() -> None:
    found = violations()
    unexpected = {m: v for m, v in found.items() if m not in EXCEPTIONS}
    assert not unexpected, f"reaches the hypervisor outside the backend: {unexpected}"


def test_the_exceptions_only_shrink() -> None:
    found = violations()
    stale = sorted(m for m in EXCEPTIONS if m not in found)
    assert not stale, f"no longer needed, remove from EXCEPTIONS: {stale}"
