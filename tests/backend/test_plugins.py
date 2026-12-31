"""Tools > Plugins: nothing runs before it is allowed, and what it may add."""

from __future__ import annotations

import io
import shutil
import textwrap
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.plugin_api import LocalVm
from kvmstudio.services import plugins
from kvmstudio.services.plugins import Plugins, number_of

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .helpers import AUTH

MANIFEST = 'name = "Test hosts"\nversion = "1.0"\napi = 1\n'
CODE = """
from pathlib import Path
from kvmstudio.plugin_api import PluginError, Problem, Vm
from .names import NAMES

Path({mark!r}).write_text("ran")
STATE = dict.fromkeys(NAMES, "shutoff")

class Session:
    def __init__(self, login):
        if login.password != "right":
            raise PluginError("wrong password")
        assert login.tls is None

    def vms(self):
        return [Vm(id=n, name=n, state=s, vcpus=2, memory_mib=512) for n, s in STATE.items()]

    def power(self, vm, action):
        if action == "reset":
            raise ValueError("bug")
        STATE[vm] = "running" if action == "start" else "shutoff"

def register(api):
    api.set_server_type("Test", 1234, Session, actions=("start", "reset"), tls=False)
    api.add_check(lambda: [Problem("warn", "Too warm", "Open a window")])
    api.add_check(lambda: 1 / 0)
    api.add_vm_action("Greet", lambda vm: f"hello {{vm.name}}")
"""


@pytest.fixture
def mark(tmp_path: Path) -> Path:
    return tmp_path / "ran"


@pytest.fixture
def found(tmp_path: Path, mark: Path) -> Plugins:
    folder = tmp_path / "plugins" / "hosts"
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(MANIFEST)
    (folder / "plugin.py").write_text(textwrap.dedent(CODE).format(mark=str(mark)))
    (folder / "names.py").write_text('NAMES = ["alpha", "beta"]\n')
    return Plugins(tmp_path / "plugins", tmp_path / "plugins.json")


def test_nothing_runs_before_it_is_allowed(found: Plugins, mark: Path, tmp_path: Path) -> None:
    found.load_allowed()
    (plugin,) = found.all()
    assert (plugin.status, mark.exists()) == ("off", False)
    with pytest.raises(ApiException) as exc:
        found.allow("hosts", "0" * 64)
    assert (exc.value.code, mark.exists()) == ("plugin.changed", False)
    assert found.allow("hosts", plugin.digest).status == "on"
    assert mark.exists()

    # At the next start it runs by itself, unless its files changed since.
    mark.unlink()
    again = Plugins(tmp_path / "plugins", tmp_path / "plugins.json")
    again.load_allowed()
    assert (again.all()[0].status, mark.exists()) == ("on", True)
    mark.unlink()
    (tmp_path / "plugins" / "hosts" / "names.py").write_text("NAMES = []\n")
    again = Plugins(tmp_path / "plugins", tmp_path / "plugins.json")
    again.load_allowed()
    assert (again.all()[0].status, mark.exists()) == ("changed", False)


@pytest.mark.parametrize(
    ("name", "content", "said"),
    [
        ("plugin.toml", "name = 1", "name"),
        ("plugin.toml", MANIFEST.replace("api = 1", "api = 9"), "API 9"),
        ("plugin.toml", "[", ""),
        ("plugin.py", None, "no plugin.py"),
    ],
)
def test_unusable(found: Plugins, name: str, content: str | None, said: str) -> None:
    path = found.folder / "hosts" / name
    path.unlink() if content is None else path.write_text(content)
    (plugin,) = found.all()
    assert plugin.status == "unusable"
    assert said in plugin.error
    with pytest.raises(ApiException):
        found.allow("hosts", plugin.digest)


def test_a_link_is_refused(found: Plugins) -> None:
    (found.folder / "hosts" / "more.py").symlink_to("/etc/passwd")
    assert found.all()[0].status == "unusable"
    (found.folder / "other").symlink_to(found.folder / "hosts")
    assert [p.id for p in found.all()] == ["hosts"]


def test_a_plugin_that_breaks_is_told_and_brings_nothing(found: Plugins) -> None:
    (found.folder / "hosts" / "plugin.py").write_text("def register(api): api.nothing()\n")
    plugin = found.allow("hosts", found.all()[0].digest)
    assert plugin.status == "failed"
    assert "nothing" in plugin.error
    assert found.server_types() == {}


def _zip(files: dict[str, str], link: str = "") -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, content in files.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 if name == link else 0o100644) << 16
            out.writestr(info, content)
    return data.getvalue()


def test_added_from_a_zip_and_updated(found: Plugins) -> None:
    files = {"other_one/plugin.toml": MANIFEST, "other_one/plugin.py": "def register(api): ..."}
    added = found.add(_zip(files))
    assert (added.id, added.status) == ("other_one", "off")
    found.allow("other_one", added.digest)
    files["other_one/plugin.py"] += "\n# new\n"
    assert found.add(_zip(files)).status == "changed"
    flat = {k.partition("/")[2]: v for k, v in files.items()}
    assert found.add(_zip(flat)).id == "test_hosts"
    found.remove("other_one")
    assert not (found.folder / "other_one").exists()


@pytest.mark.parametrize("name", ["../evil", "/etc/evil", "a/../../evil", "a\\b", "c:evil", "link"])
def test_a_zip_stays_in_its_folder(found: Plugins, tmp_path: Path, name: str) -> None:
    with pytest.raises(ApiException) as exc:
        found.add(_zip({"plugin.toml": MANIFEST, "plugin.py": "", name: "x"}, link="link"))
    assert exc.value.code == "plugin.unusable"
    assert not list(tmp_path.rglob("*evil*"))


def test_a_zip_that_grows_is_refused(found: Plugins, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plugins, "MAX_SIZE", 1000)
    with pytest.raises(ApiException):
        found.add(_zip({"plugin.toml": MANIFEST, "plugin.py": "#" * 2000}))
    with pytest.raises(ApiException):
        found.add(b"not a zip")


def test_vms_get_a_number_that_stays() -> None:
    assert number_of("104") == 104
    assert number_of("alpha") == number_of("alpha") != number_of("beta")
    assert 2**31 <= number_of("alpha") < 2**53  # a whole number in a browser


def test_its_servers_checks_and_actions(
    found: Plugins, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    backend = FakeBackend()
    app = create_app(Config(), backend, TOKEN, mode="web")
    app.state.plugins = found
    http = TestClient(app, base_url="http://127.0.0.1", headers=AUTH)
    listed = http.get("/api/plugins").json()["plugins"][0]
    body = {"plugin": "hosts", "host": "h", "port": 1, "username": "u", "password": "right"}
    assert (
        http.post("/api/plugins/servers", json=body).json()["error"]["code"] == "plugin.not_found"
    )

    on = http.post("/api/plugins/hosts/allow", json={"digest": listed["digest"]}).json()
    assert (on["status"], on["server_type"]["actions"]) == ("on", ["start", "reset"])
    bad = http.post("/api/plugins/servers", json={**body, "password": "no"}).json()["error"]
    assert bad == {"code": "plugin.failed", "detail": "wrong password"}
    server = http.post("/api/plugins/servers", json=body).json()
    assert server["id"].startswith("plug-hosts-")
    vms = f"/api/plugins/servers/{server['id']}/vms"
    first = http.get(vms).json()[0]
    assert (first["name"], first["state"]) == ("alpha", "shutoff")
    power = f"{vms}/{first['vmid']}/power"
    assert http.post(power, json={"action": "start"}).status_code == 204
    assert http.get(vms).json()[0]["state"] == "running"

    def code(answer: Any) -> str:
        return str(answer.json()["error"]["code"])

    assert code(http.post(power, json={"action": "pause"})) == "plugin.no_action"
    assert code(http.post(power, json={"action": "reset"})) == "plugin.failed"
    assert code(http.post(f"{vms}/7/power", json={"action": "start"})) == "pve.no_vm"

    said = [f for f in http.get("/api/diagnostics").json()["findings"] if f["part"] == "plugins"]
    assert [f["detail"] for f in said] == [
        "Too warm|Open a window",
        "ZeroDivisionError: division by zero|",
    ]
    http.post("/api/plugins/hosts/refuse")
    assert http.get("/api/plugins/servers").json() == []
    assert code(http.get(vms)) == "plugin.not_found"


SERVER_CODE = """
def told(server, vm=None):
    more = [] if vm is None else [vm.id, vm.name]
    return " ".join([server.kind, server.state, str(server.session is not None),
                     str(server.request is not None), *more])

class Session:
    def __init__(self, login): pass
    def vms(self):
        from kvmstudio.plugin_api import Vm
        return [Vm(id="web-1", name="web", state="running")]
    def power(self, vm, action): pass

def register(api):
    api.set_server_type("Test", 1234, Session, tls=False)
    api.add_server_action("Anywhere", told, states=())
    api.add_server_action("Wake", told, kinds=("proxmox",), states=("unreachable",),
                          servers=("lab",), confirm="Sure?", button=True)
    api.add_server_vm_action("On", told, states=("running",))
    api.add_server_vm_action("Off", told, states=("shutoff",))
"""


def test_actions_on_servers_and_their_vms(
    found: Plugins, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    folder = tmp_path / "plugins" / "hosts"
    (folder / "plugin.toml").write_text(MANIFEST.replace("api = 1", "api = 2"))
    (folder / "plugin.py").write_text(SERVER_CODE)
    app = create_app(Config(), FakeBackend(), TOKEN, mode="web")
    app.state.plugins = found
    http = TestClient(app, base_url="http://127.0.0.1", headers=AUTH)
    digest = http.get("/api/plugins").json()["plugins"][0]["digest"]
    on = http.post("/api/plugins/hosts/allow", json={"digest": digest}).json()
    assert on["server_actions"][1] == {
        "name": "Wake", "on": "server", "kinds": ["proxmox"], "servers": ["lab"],
        "states": ["unreachable"], "confirm": "Sure?", "button": True,
    }  # fmt: skip
    body = {"plugin": "hosts", "host": "h", "port": 1, "username": "u", "password": "x"}
    server = http.post("/api/plugins/servers", json=body).json()["id"]

    def act(number: int, **more: Any) -> str:
        where = {"server": server, **more}
        answer = http.post(f"/api/plugins/hosts/server-actions/{number}", json=where).json()
        if "error" in answer:
            return str(answer["error"]["code"])
        while (task := http.get(f"/api/tasks/{answer['id']}").json())["state"] == "running":
            time.sleep(0.01)
        return str(task["result"].get("message") or task["error_code"])

    vmid = http.get(f"/api/plugins/servers/{server}/vms").json()[0]["vmid"]
    assert act(0) == "plugin connected True False"
    assert act(0, unreachable=True) == "plugin unreachable True False"
    # Its own name for the VM, not the number the interface gives.
    assert act(2, vmid=vmid) == "plugin connected True False web-1 web"
    # Not offered there: refused, whatever the interface asks.
    assert act(1) == act(3, vmid=vmid) == act(2) == act(0, vmid=vmid) == "plugin.no_action"
    assert act(9) == "plugin.not_found"
    http.post(f"/api/plugins/servers/{server}/disconnect")
    assert act(0) == "plugin disconnected False False"
    assert act(0, server="pve-none") == "pve.no_server"


def test_older_plugins_still_load(found: Plugins, tmp_path: Path) -> None:
    manifest = tmp_path / "plugins" / "hosts" / "plugin.toml"
    for version, status in ((1, "off"), (2, "off"), (3, "off"), (4, "off"), (5, "unusable")):
        manifest.write_text(MANIFEST.replace("api = 1", f"api = {version}"))
        assert found.all()[0].status == status


def test_an_action_answers_with_a_sentence(found: Plugins) -> None:
    found.allow("hosts", found.all()[0].digest)
    vm = LocalVm("u", "web", "running", lambda _c: (0, ""))
    assert found.act("hosts", 0, vm) == "hello web"
    with pytest.raises(ApiException):
        found.act("hosts", 5, vm)


def test_the_example_can_be_read() -> None:
    folder = Path(__file__).parents[2] / "examples" / "plugins"
    listed = Plugins(folder, folder / "none.json").all()
    assert [(p.id, p.status) for p in listed] == [("libvirt_ssh", "off"), ("notebook", "off")]


def test_the_windows_of_the_notebook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    examples = Path(__file__).parents[2] / "examples" / "plugins"
    folder = tmp_path / "plugins"
    shutil.copytree(examples / "notebook", folder / "notebook")
    backend = FakeBackend()
    vm = {"uuid": backend.state.add_vm("web").uuid}
    app = create_app(Config(), backend, TOKEN, mode="desktop")
    app.state.plugins = found = Plugins(folder, tmp_path / "plugins.json")
    found.allow("notebook", found.all()[0].digest)
    http = TestClient(app, base_url="http://127.0.0.1", headers=AUTH)
    listed = http.get("/api/plugins").json()["plugins"][0]
    assert [(w["name"], w["on"], w["menu"], w["button"]) for w in listed["windows"]] == [
        ("All Notes", "app", "Notebook", True),
        ("Notes…", "vm", "", False),
    ]
    windows = "/api/plugins/notebook/windows"

    # Only where it is offered.
    assert http.post(f"{windows}/1", json={}).json()["error"]["code"] == "plugin.no_action"
    assert http.post(f"{windows}/0", json=vm).json()["error"]["code"] == "plugin.no_action"
    assert http.post(f"{windows}/7", json={}).status_code == 404

    page = http.post(f"{windows}/1", json=vm).json()["path"]
    anyone = TestClient(app, base_url="http://127.0.0.1")  # a frame sends no token
    shown = anyone.get(page)
    assert "<textarea" in shown.text
    policy = shown.headers["content-security-policy"]
    # An origin of its own: with ours, a page would read the token.
    assert policy.startswith("sandbox ")
    assert "allow-same-origin" not in policy
    assert "frame-ancestors 'self'" in policy
    assert shown.headers["x-frame-options"] == "SAMEORIGIN"
    beside = page.rpartition("/")[0]
    kinds = {
        name: anyone.get(f"{beside}/{name}").headers["content-type"].partition(";")[0]
        for name in ("note.js", "style.css", "kvmstudio.js")
    }
    assert kinds == {
        "note.js": "text/javascript",
        "style.css": "text/css",
        "kvmstudio.js": "text/javascript",
    }
    # Neither the code of the plugin, nor anything else of the computer.
    for name in ("../plugin.py", "%2e%2e/plugin.py", "..%2f..%2fplugins.json", "/etc/passwd", ""):
        assert anyone.get(f"{beside}/{name}").status_code == 404
    assert anyone.get("/plugin-pages/guess/note.html").status_code == 404

    def ask(place: dict[str, str], data: object, number: int = 1) -> Any:
        body = {"place": place, "data": data}
        return http.post(f"{windows}/{number}/ask", json=body).json()

    assert ask(vm, {"do": "write", "text": "Backed up"}) == {"answer": "Backed up"}
    assert ask(vm, {"do": "read"}) == {"answer": "Backed up"}
    assert ask({}, {"do": "list"}, 0) == {"answer": [{"name": "web", "text": "Backed up"}]}
    assert ask(vm, {})["error"] == {"code": "plugin.failed", "detail": "KeyError: 'do'"}
    # What it keeps is not among its files, which would turn it off.
    assert found.all()[0].status == "on"

    (folder / "notebook" / "web" / "note.js").write_text("changed()")
    assert http.post(f"{windows}/1", json=vm).json()["error"]["code"] == "plugin.changed"
    http.post("/api/plugins/notebook/refuse")
    assert anyone.get(page).status_code == 404


@pytest.mark.parametrize("page", ["/etc/a.html", "../a.html", "a.txt", "missing.html"])
def test_a_window_shows_a_page_of_its_plugin(found: Plugins, tmp_path: Path, page: str) -> None:
    code = f"def register(api):\n    api.add_window('W', {page!r})\n"
    (tmp_path / "plugins" / "hosts" / "plugin.py").write_text(code)
    plugin = found.allow("hosts", found.all()[0].digest)
    assert (plugin.status, page in plugin.error) == ("failed", True)
