"""join_libvirt: the account comes from the kernel, never from the request.

What is started and opened is fixed too: the libvirt of this system.
"""

from __future__ import annotations

import grp
import json
import os
import pwd
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kvmstudio_helper import server
from kvmstudio_helper.config import HelperConfig
from kvmstudio_helper.errors import HelperError
from kvmstudio_helper.ops import join_libvirt
from kvmstudio_helper.polkit import Peer

ALICE = Peer(pid=4242, uid=1000, gid=1000)


def _user(name: str, uid: int, gid: int) -> pwd.struct_passwd:
    return pwd.struct_passwd((name, "x", uid, gid, "", f"/home/{name}", "/bin/bash"))


@pytest.fixture
def accounts(monkeypatch: pytest.MonkeyPatch) -> dict[int, pwd.struct_passwd]:
    users = {
        1000: _user("alice", 1000, 1000),
        1001: _user("bob", 1001, 1001),
        1002: _user("-rf", 1002, 1002),
        65534: _user("nobody", 65534, 65534),
    }
    members = ["bob"]

    def by_uid(uid: int) -> pwd.struct_passwd:
        return users[uid]

    def by_name(name: str) -> grp.struct_group:
        if name != "libvirt":
            raise KeyError(name)
        return grp.struct_group(("libvirt", "x", 975, members))

    monkeypatch.setattr(join_libvirt, "user_by_uid", by_uid)
    monkeypatch.setattr(join_libvirt, "group_by_name", by_name)
    return users


@pytest.fixture(autouse=True)
def system(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """A system with the single service, and its socket open to the group alone."""
    monkeypatch.setattr(join_libvirt, "UNITS", tmp_path)
    monkeypatch.setattr(join_libvirt, "SOCKETS", tmp_path)
    (tmp_path / "libvirtd.socket").touch()
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(str(tmp_path / "libvirt-sock"))
        os.chmod(tmp_path / "libvirt-sock", 0o660)
        yield tmp_path


ACTIVE = ["systemctl", "is-active", "--quiet", "--", "libvirtd.socket", "libvirtd.service"]
ENABLED = ["systemctl", "is-enabled", *ACTIVE[2:]]
MODULAR = [
    f"virt{name}.socket" for name in ("qemud", "networkd", "storaged", "nodedevd", "secretd")
]


def opened(system: Path, uid: int, name: str = "libvirt-sock") -> list[str]:
    return ["setfacl", "-m", f"u:{uid}:rw", "--", str(system / name)]


def call(
    request: object,
    peer: Peer = ALICE,
    *,
    allow: bool = True,
    failing: tuple[str, ...] = (),
) -> tuple[dict[str, Any], list[list[str]], list[str]]:
    """failing: the questions systemctl answers no to."""
    ran: list[list[str]] = []
    asked: list[str] = []

    def authorizer(action: str, who: Peer) -> bool:
        assert who == peer
        asked.append(action)
        return allow

    def runner(argv: list[str], fds: tuple[int, ...]) -> None:
        ran.append(argv)
        if argv[1] in failing:
            raise HelperError("failed", "no")

    raw = request if isinstance(request, bytes) else json.dumps(request).encode()
    config = HelperConfig(Path("/nonexistent.sock"), None, (), Path("/nonexistent/state.json"))
    answer = server.handle(raw, peer, config, authorizer=authorizer, runner=runner)
    return answer, ran, asked


JOIN = {"op": "join_libvirt", "params": {}}


def test_adds_the_calling_account(accounts: object, system: Path) -> None:
    answer, ran, asked = call(JOIN)
    assert answer == {"ok": True, "result": {"user": "alice", "already": False}}
    assert ran == [
        ACTIVE,
        ["usermod", "-a", "-G", "libvirt", "--", "alice"],
        opened(system, 1000),
    ]
    assert asked == ["org.kvmstudio.helper.join-libvirt"]


def test_a_member_is_let_in_before_the_next_login(accounts: object, system: Path) -> None:
    answer, ran, _ = call(JOIN, Peer(1, 1001, 1001))
    assert answer["result"] == {"user": "bob", "already": True}
    assert ran == [ACTIVE, opened(system, 1001)]


def test_a_stopped_service_is_started(accounts: object, system: Path) -> None:
    _, ran, _ = call(JOIN, failing=("is-active",))
    assert ran[:3] == [ACTIVE, ENABLED, ["systemctl", "start", "--", "libvirtd.socket"]]


def test_a_service_never_enabled_is_enabled(accounts: object, system: Path) -> None:
    for unit in MODULAR:
        (system / unit).touch()
    _, ran, _ = call(JOIN, failing=("is-active", "is-enabled"))
    assert ran[4] == ["systemctl", "enable", "--now", "--", *MODULAR]


def test_nothing_is_done_without_libvirt(accounts: object, system: Path) -> None:
    (system / "libvirtd.socket").unlink()
    answer, ran, _ = call(JOIN)
    assert answer["error"] == "failed"
    assert ran == []


def test_only_sockets_kept_to_the_group_are_opened(accounts: object, system: Path) -> None:
    os.chmod(system / "libvirt-sock", 0o666)  # noqa: S103 (polkit decides there)
    (system / "virtqemud-sock").symlink_to(system / "libvirt-sock")
    _, ran, _ = call(JOIN, Peer(1, 1001, 1001))
    assert ran == [ACTIVE]


def test_refused_authorization_runs_nothing(accounts: object) -> None:
    answer, ran, _ = call(JOIN, allow=False)
    assert answer["error"] == "not_authorized"
    assert ran == []


@pytest.mark.parametrize("uid", [0, 1, 999, 65534, 4000])
def test_root_system_and_unknown_accounts_are_refused(accounts: object, uid: int) -> None:
    answer, ran, asked = call(JOIN, Peer(1, uid, uid))
    assert answer["error"] == "not_allowed"
    assert (ran, asked) == ([], ["org.kvmstudio.helper.join-libvirt"])


def test_account_name_that_looks_like_an_option(accounts: object) -> None:
    answer, ran, _ = call(JOIN, Peer(1, 1002, 1002))
    assert answer["error"] == "not_allowed"
    assert ran == []


@pytest.mark.parametrize(
    "params",
    [{"user": "root"}, {"uid": 0}, {"group": "wheel"}, {"user": "bob", "group": "libvirt"}],
)
def test_no_parameter_is_accepted(accounts: object, params: dict[str, object]) -> None:
    answer, ran, asked = call({"op": "join_libvirt", "params": params})
    assert answer["error"] == "invalid_params"
    assert (ran, asked) == ([], [])


@pytest.mark.parametrize(
    "raw",
    [
        b'{"op": "join_libvirt", "params": {}, "uid": 0}',
        b'{"op": "join_libvirt", "params": {}, "params": {"uid": 0}}',
        b'{"op": "join_libvirt", "params": null}',
        b'{"op": "join_libvirt ", "params": {}}',
        b'{"op": "JOIN_LIBVIRT", "params": {}}',
    ],
)
def test_malformed_requests(accounts: object, raw: bytes) -> None:
    answer, ran, asked = call(raw)
    assert answer["error"] in {"bad_request", "unknown_operation"}
    assert (ran, asked) == ([], [])


def test_missing_group(accounts: object, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_group(name: str) -> grp.struct_group:
        raise KeyError(name)

    monkeypatch.setattr(join_libvirt, "group_by_name", no_group)
    assert call(JOIN)[0]["error"] == "failed"


# remove_package: same shape, no parameters, fixed package name


APT = [
    "--setenv=DEBIAN_FRONTEND=noninteractive",
    "--",
    "apt-get",
    "-o",
    "DPkg::Lock::Timeout=600",
    "purge",
    "-y",
    "kvm-studio",
]


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ("", ["--", "dnf", "remove", "-y", "kvm-studio"]),
        ("local/kvm-studio-1.2.8-1/desc", ["--", "pacman", "-R", "--noconfirm", "kvm-studio"]),
        ("dpkg.list", APT),
    ],
)
def test_remove_package_runs_outside_the_helper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, record: str, expected: list[str]
) -> None:
    """Every package manager is there: the one that installed the package removes it."""
    from kvmstudio_helper.ops import remove_package

    monkeypatch.setattr(remove_package, "which", lambda name: name)
    monkeypatch.setattr(remove_package, "DPKG_RECORD", tmp_path / "dpkg.list")
    monkeypatch.setattr(remove_package, "PACMAN_RECORDS", tmp_path / "local")
    if record:
        (tmp_path / record).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / record).touch()
    answer, ran, asked = call({"op": "remove_package", "params": {}})
    assert answer == {"ok": True, "result": {"unit": "kvm-studio-removal"}}
    assert ran == [
        ["systemctl", "reset-failed", "kvm-studio-removal.service"],
        ["systemd-run", "--unit=kvm-studio-removal", "--quiet", *expected],
    ]
    assert asked == ["org.kvmstudio.helper.remove-package"]


@pytest.mark.parametrize(
    "params", [{"package": "systemd"}, {"package": "kvm-studio"}, {"command": "rm -rf /"}]
)
def test_remove_package_takes_no_parameter(params: dict[str, object]) -> None:
    answer, ran, asked = call({"op": "remove_package", "params": params})
    assert answer["error"] == "invalid_params"
    assert (ran, asked) == ([], [])


def test_remove_package_refused_runs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from kvmstudio_helper.ops import remove_package

    monkeypatch.setattr(remove_package, "which", lambda name: name)
    answer, ran, _ = call({"op": "remove_package", "params": {}}, allow=False)
    assert answer["error"] == "not_authorized"
    assert ran == []


# upgrade_package: no parameters, and only from the repository that was added


@pytest.fixture
def repository(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from kvmstudio_helper.ops import upgrade_package

    monkeypatch.setattr(upgrade_package, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(upgrade_package, "DPKG_RECORD", tmp_path / "dpkg.list")
    monkeypatch.setattr(upgrade_package, "APT_SOURCE", tmp_path / "apt.sources")
    monkeypatch.setattr(upgrade_package, "DNF_SOURCE", tmp_path / "dnf.repo")
    return tmp_path


UPGRADE = {"op": "upgrade_package", "params": {}}


def test_upgrade_package_with_apt_reads_its_repository_only(repository: Path) -> None:
    (repository / "dpkg.list").touch()
    (repository / "apt.sources").touch()
    answer, ran, asked = call(UPGRADE)
    assert answer == {"ok": True, "result": {"unit": "kvm-studio-upgrade"}}
    assert asked == ["org.kvmstudio.helper.upgrade-package"]
    assert ran[0] == ["systemctl", "reset-failed", "kvm-studio-upgrade.service"]
    command = ran[1]
    assert command[:3] == ["systemd-run", "--unit=kvm-studio-upgrade", "--quiet"]
    lists = next(a for a in command if a.startswith("--property=ExecStartPre="))
    assert f"Dir::Etc::sourcelist={repository / 'apt.sources'}" in lists
    assert "Dir::Etc::sourceparts=-" in lists
    assert command[-4:] == ["install", "--only-upgrade", "-y", "kvm-studio"]


def test_upgrade_package_with_dnf(repository: Path) -> None:
    (repository / "dnf.repo").touch()
    _answer, ran, _asked = call(UPGRADE)
    assert ran[1][3:] == [
        "--",
        "dnf",
        "upgrade",
        "-y",
        "--refresh",
        "--repo=kvm-studio",
        "kvm-studio",
    ]


def test_upgrade_package_adds_the_repository_for_a_package_from_a_file(repository: Path) -> None:
    _answer, ran, asked = call(UPGRADE)
    assert ran[0] == ["rpm", "-q", "--quiet", "kvm-studio"]
    assert ran[2][4:6] == ["dnf", "upgrade"]
    assert asked == ["org.kvmstudio.helper.upgrade-package"]
    # The very file the project publishes.
    script = Path(__file__).parents[2] / "packaging" / "repository.sh"
    published = script.read_text().split('kvm-studio.repo" <<EOF\n')[1].split("EOF")[0]
    site = "https://rm-networks.github.io/KVM-Studio"
    assert (repository / "dnf.repo").read_text() == published.replace("$url", site)


def test_upgrade_package_refused_adds_no_repository(repository: Path) -> None:
    answer, ran, _ = call(UPGRADE, allow=False)
    assert (answer["error"], ran) == ("not_authorized", [])
    assert not (repository / "dnf.repo").exists()


def test_upgrade_package_without_the_repository_runs_nothing(repository: Path) -> None:
    (repository / "dpkg.list").touch()
    answer, ran, _asked = call(UPGRADE)
    assert (answer["error"], ran) == ("no_repository", [])


@pytest.mark.parametrize(
    "params",
    [
        {"package": "systemd"},
        {"version": "1.0"},
        {"repository": "https://evil.example"},
        {"options": "--allow-unauthenticated"},
    ],
)
def test_upgrade_package_takes_no_parameter(repository: Path, params: dict[str, object]) -> None:
    (repository / "dnf.repo").touch()
    answer, ran, asked = call({"op": "upgrade_package", "params": params})
    assert answer["error"] == "invalid_params"
    assert (ran, asked) == ([], [])


def test_upgrade_package_refused_runs_nothing(repository: Path) -> None:
    (repository / "dnf.repo").touch()
    answer, ran, _ = call(UPGRADE, allow=False)
    assert (answer["error"], ran) == ("not_authorized", [])
