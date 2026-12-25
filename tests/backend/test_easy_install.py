"""Easy Install: what images say, the answer files, and the end of an installation."""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from kvmstudio.app import create_app
from kvmstudio.backend import Failed
from kvmstudio.backend.common import tools_cd
from kvmstudio.config import Config
from kvmstudio.errors import ApiException
from kvmstudio.services import answers, easy_install, install_media
from kvmstudio.services.answers import Answers

from .conftest import TOKEN
from .fake_backend import FakeBackend
from .helpers import AUTH

NS = {"u": "urn:schemas-microsoft-com:unattend"}
PASSWORD = "Un-Mot-2-<Passe>&"
needs_xorriso = pytest.mark.skipif(shutil.which("xorriso") is None, reason="needs xorriso")


def image(index: int, name: str, kind: str = "Client", arch: str = "9") -> str:
    return (
        f'<IMAGE INDEX="{index}"><DISPLAYNAME>{name}</DISPLAYNAME><WINDOWS><ARCH>{arch}</ARCH>'
        f"<INSTALLATIONTYPE>{kind}</INSTALLATIONTYPE><LANGUAGES><DEFAULT>fr-FR</DEFAULT>"
        "</LANGUAGES><VERSION><BUILD>26100</BUILD></VERSION></WINDOWS></IMAGE>"
    )


def windows_iso(path: Path, about: str) -> Path:
    """The little of a UDF image of Microsoft that is read."""
    sectors: dict[int, bytes] = {16: b"\x01CD001" + bytes(34) + b"WINDOWS".ljust(32)}
    sectors[256] = struct.pack("<H", 2) + bytes(14) + struct.pack("<II", 3 * 2048, 32)
    part, volume = bytearray(2048), bytearray(2048)
    struct.pack_into("<H", part, 0, 5)
    struct.pack_into("<I", part, 188, 300)
    struct.pack_into("<H", volume, 0, 6)
    sectors[32], sectors[33], sectors[34] = bytes(part), bytes(volume), struct.pack("<H", 8)
    files = bytearray(2048)
    struct.pack_into("<I", files, 404, 1)
    sectors[300] = bytes(files)

    def entry(at: int, length: int, place: int) -> None:
        block = bytearray(2048)
        struct.pack_into("<H", block, 0, 261)
        struct.pack_into("<Q", block, 56, length)
        struct.pack_into("<IIII", block, 168, 0, 8, length, place)
        sectors[300 + at] = bytes(block)

    def folder(name: str, at: int) -> bytes:
        raw = b"\x08" + name.encode()
        record = bytearray(38) + raw
        record[19] = len(raw)
        struct.pack_into("<I", record, 24, at)
        return bytes(record) + bytes(-len(record) % 4)

    text = about.encode("utf-16")
    wim = bytearray(208)
    wim[:8] = b"MSWIM\0\0\0"
    struct.pack_into("<QQ", wim, 72, len(text), 208)
    listing, sources = folder("sources", 3), folder("INSTALL.WIM", 5)
    entry(1, len(listing), 2)
    entry(3, len(sources), 4)
    entry(5, 208 + len(text), 6)
    sectors[302], sectors[304], sectors[306] = listing, sources, bytes(wim) + text
    with path.open("wb") as file:
        for number, data in sectors.items():
            file.seek(number * 2048)
            file.write(data)
        file.truncate(400 * 2048)
    return path


def linux_iso(
    folder: Path,
    label: str = "Ubuntu-Server 26.04.1 LTS amd64",
    boot: tuple[str, str] = ("casper/vmlinuz", "casper/initrd"),
) -> Path:
    for path, content in zip(boot, (b"kernel", b"initrd"), strict=True):
        file = folder / "cd" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
    dest = folder / "iso" / "linux.iso"
    dest.parent.mkdir(exist_ok=True)
    args = ["xorriso", "-as", "mkisofs", "-quiet", "-V", label, "-r", "-o", str(dest)]
    subprocess.run([*args, str(folder / "cd")], check=True, capture_output=True)  # noqa: S603
    return dest


def test_a_windows_image_says_its_editions(tmp_path: Path) -> None:
    about = f"<WIM>{image(1, 'Famille')}{image(2, 'Pro')}{image(3, 'Pro 32', arch='0')}</WIM>"
    found = install_media.read_media(windows_iso(tmp_path / "w.iso", about))
    assert (found.system, [e.name for e in found.editions]) == ("windows11", ["Famille", "Pro"])
    assert found.editions[0].language == "fr-FR"
    server = install_media.described(f"<WIM>{image(1, 'Standard', 'Server Core')}</WIM>")
    assert server.system == "windows-server"


@pytest.mark.parametrize("content", [b"", b"x" * 40000, b"\0" * 32769 + b"CD001" + b"\0" * 900000])
def test_any_other_file_is_refused(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "x.iso").write_bytes(content)
    with pytest.raises(ApiException) as refused:
        install_media.read_media(tmp_path / "x.iso")
    assert refused.value.code == "easy.unknown_media"


def given(**values: object) -> Answers:
    base = {"user": "lab", "password": PASSWORD, "computer": "VM", "region": "fr-FR"}
    return Answers(**{**base, **values})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("system", "values", "code"),
    [
        ("ubuntu", {"user": "Lab"}, "easy.bad_user"),
        ("ubuntu", {"user": "root"}, "easy.bad_user"),
        ("ubuntu", {"user": "a\nb"}, "easy.bad_user"),
        ("ubuntu", {"user": "lab\n"}, "easy.bad_user"),
        ("debian", {"user": "www-data"}, "easy.bad_user"),
        ("debian", {"user": "a b"}, "easy.bad_user"),
        ("fedora", {"user": "wheel"}, "easy.bad_user"),
        ("fedora", {"password": "a\n%end"}, "easy.bad_password"),
        ("windows11", {"user": "a/b"}, "easy.bad_user"),
        ("windows11", {"user": "Administrator"}, "easy.bad_user"),
        ("windows11", {"user": "lab."}, "easy.bad_user"),
        ("windows11", {"password": "a\x00b"}, "easy.bad_password"),
        ("windows11", {"password": ""}, "easy.bad_password"),
        ("windows-server", {"password": "facile"}, "easy.weak_password"),
        ("windows-server", {"password": "Lab-12345"}, "easy.weak_password"),
        ("windows11", {"region": "xx-XX"}, "easy.bad_region"),
        ("windows11", {"product_key": "ABC"}, "easy.bad_key"),
    ],
)
def test_what_a_system_would_refuse_is_said_before(
    system: str, values: dict[str, object], code: str
) -> None:
    with pytest.raises(ApiException) as refused:
        answers.check(given(**values), system)
    assert refused.value.code == code


def test_accepted_answers() -> None:
    for system in ("ubuntu", "windows11", "windows-server"):
        answers.check(given(product_key="ABCDE-12345-ABCDE-12345-ABCDE"), system)


def test_computer_names() -> None:
    assert answers.computer_name("Windows 11 (essai)") == "Windows-11-essa"
    assert answers.computer_name("2025") == "vm-2025"
    assert answers.computer_name("é") == "vm"


def test_ubuntu_gets_a_hash_and_not_the_password() -> None:
    made = answers.ubuntu(given(ssh=True, region="fr-CH", time_zone="Europe/Zurich"))
    assert PASSWORD not in made["user-data"]
    head, _, text = made["user-data"].partition("\n")
    install = json.loads(text)["autoinstall"]
    assert head == "#cloud-config"
    assert install["identity"]["password"].startswith("$6$")
    assert install["keyboard"] == {"layout": "ch", "variant": "fr"}
    assert install["ssh"] == {"install-server": True, "allow-pw": True}


def test_debian_is_asked_nothing() -> None:
    made = answers.debian(given(ssh=True, region="nl-NL"), network=True)
    assert PASSWORD not in made
    asked = dict(line.split(" ", 2)[1:] for line in made.splitlines())
    assert asked["debian-installer/locale"] == "string nl_NL.UTF-8"
    assert asked["keyboard-configuration/xkb-keymap"] == "select us"
    assert asked["passwd/user-password-crypted"].startswith("password $6$")
    assert asked["debian-installer/exit/poweroff"] == "boolean true"
    assert "XKBVARIANT=intl" in asked["preseed/late_command"]
    assert asked["pkgsel/include"] == "string openssh-server"
    # A network that leads nowhere is taken for none: no question then.
    assert "Do not configure" in asked["netcfg/dhcp_options"]
    assert "wget" in asked["partman/early_command"]
    assert "'openssh-server qemu-guest-agent'" in asked["partman/early_command"]
    alone = answers.debian(given(region="fr-CH"), network=False)
    assert "d-i netcfg/enable boolean false\n" in alone
    assert "d-i apt-setup/use_mirror boolean false\n" in alone
    assert "xkb-keymap select ch(fr)\n" in alone
    assert "wget" not in alone


# The keyboards the installer of Debian 13 offers: it takes "us" for any other name.
DEBIAN_KEYMAPS = """us al ara es(ast) bd by in(ben) be dz ba br gb bg bg(phonetic) mm ca ca(multix)
es(cat) cn hr cz dk nl us(dvorak) bt epo ee et fi fr(latin9) ge de gr hu is ie it jp kz la latam
lv lt mk no pl pt ro ru rs sk si es se ch(fr) ch tr ua vn"""


@pytest.mark.parametrize("region", answers.REGIONS)
def test_debian_knows_the_keyboard_of_each_region(region: str) -> None:
    text = answers.debian(given(region=region), network=False)
    found = re.search(r"xkb-keymap select (\S+)\n", text)
    assert found is not None
    assert found[1] in DEBIAN_KEYMAPS.split()
    assert found[1].split("(")[0] == answers.REGIONS[region].layout


def test_the_kickstart_of_fedora() -> None:
    made = answers.fedora(given(region="nl-NL"))["ks.cfg"]
    assert PASSWORD not in made
    lines = made.splitlines()
    assert lines[0] == "poweroff"
    assert "keyboard --xlayouts='us (intl)'" in lines
    assert "services --disabled=sshd" in lines
    assert "rootpw --lock" in lines
    assert "services --enabled=sshd" in answers.fedora(given(ssh=True))["ks.cfg"]


@pytest.mark.skipif(shutil.which("cpio") is None, reason="needs cpio")
@pytest.mark.parametrize("size", [0, 5, 4096])
def test_a_file_added_to_the_memory_of_an_installer(tmp_path: Path, size: int) -> None:
    initrd = tmp_path / "initrd"
    initrd.write_bytes(b"x" * size)
    answers.add_to_initrd(initrd, "preseed.cfg", "é: réponse\n")
    assert initrd.stat().st_mode & 0o077 == 0
    at = -(-size // 4) * 4
    args = ["cpio", "-i", "--quiet", "--to-stdout", "preseed.cfg"]
    found = subprocess.run(args, input=initrd.read_bytes()[at:], capture_output=True, check=True)  # noqa: S603
    assert found.stdout.decode() == "é: réponse\n"


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")
@pytest.mark.parametrize("password", ["a", "é" * 30, "x" * 70])
def test_the_hash_is_the_one_of_crypt(password: str) -> None:
    args = ["openssl", "passwd", "-6", "-salt", "abcdefgh", "-stdin"]
    made = subprocess.run(args, input=password.encode(), capture_output=True, check=True)  # noqa: S603
    assert answers.sha512_crypt(password, "abcdefgh") == made.stdout.decode().strip()


def test_the_answers_of_windows() -> None:
    made = answers.windows(given(edition=3, media_language="en-US"), server=True)
    root = ElementTree.fromstring(made["autounattend.xml"])  # noqa: S314
    assert root.findtext(".//u:InstallFrom/u:MetaData/u:Value", None, NS) == "3"
    assert root.findtext(".//u:InstallTo/u:PartitionID", None, NS) == "3"
    assert root.findtext(".//u:LocalAccount/u:Name", None, NS) == "lab"
    assert root.find(".//u:AdministratorPassword", NS) is not None
    assert root.find(".//u:ProductKey/u:Key", NS) is None
    assert {e.text for e in root.iterfind(".//u:UILanguage", NS)} == {"en-US"}
    assert {e.text for e in root.iterfind(".//u:UserLocale", NS)} == {"fr-FR"}
    assert PASSWORD not in made["autounattend.xml"]
    # Else the next start opens the session without asking for the password.
    last = made[answers.SETUP_SCRIPT]
    assert "AutoAdminLogon /t REG_SZ /d 0" in last
    assert last.index("DefaultPassword") < last.index("shutdown")
    assert last.index("unattend-original.xml") < last.index("shutdown")
    bios = answers.windows(given(uefi=False), server=False)["autounattend.xml"]
    assert "<PartitionID>1</PartitionID>" in bios
    assert "AdministratorPassword" not in bios


@pytest.fixture
def fake() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def app(lib_config: Config, fake: FakeBackend, frontend_dir: Path) -> TestClient:
    made = create_app(lib_config, fake, TOKEN, mode="web", frontend_dir=frontend_dir)
    return TestClient(made, base_url="http://127.0.0.1", headers=AUTH)


def asked(iso: Path, **values: object) -> dict[str, object]:
    return {"iso": str(iso), "name": "essai", "memory_mib": 2048, "vcpus": 2, "disk_gib": 20,
            "user": "lab", "password": PASSWORD, "region": "fr-FR", **values}  # fmt: skip


@needs_xorriso
def test_an_ubuntu_installation_from_start_to_end(
    app: TestClient, fake: FakeBackend, lib_config: Config, tmp_path: Path
) -> None:
    iso = linux_iso(tmp_path)
    media = app.get("/api/easy-install/media", params={"iso": str(iso)}).json()
    assert media["name"] == "Ubuntu-Server 26.04.1 LTS"
    made = app.post("/api/easy-install", json=asked(iso))
    assert made.status_code == 201, made.text
    uuid = made.json()["uuid"]
    folder = tools_cd.tools_dir(lib_config)
    cd = folder / f"install-{uuid}.iso"
    assert cd.stat().st_mode & 0o077 == 0
    assert (folder / f"install-{uuid}.vmlinuz").read_bytes() == b"kernel"
    assert [d.path for d in fake.isos.cdroms(uuid)] == [str(iso), str(cd)]

    told: list[str] = []
    easy_install.finish(fake, lib_config, told.append)
    assert cd.exists(), "still running"
    fake.vms.power(uuid, "poweroff")
    easy_install.finish(fake, lib_config, told.append)
    assert told == [uuid]
    assert list(folder.glob("install-*")) == []
    assert [d.path for d in fake.isos.cdroms(uuid)] == [None]
    assert {v.uuid: v.state for v in fake.vms.summaries()}[uuid] == "running"
    easy_install.finish(fake, lib_config, told.append)
    assert told == [uuid]


@needs_xorriso
def test_a_debian_installation_from_start_to_end(
    app: TestClient,
    fake: FakeBackend,
    lib_config: Config,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    iso = linux_iso(
        tmp_path, "Debian 13.7.0 amd64 n", ("install.amd/vmlinuz", "install.amd/initrd.gz")
    )
    media = app.get("/api/easy-install/media", params={"iso": str(iso)}).json()
    assert (media["system"], media["name"]) == ("debian", "Debian 13.7")
    uuid = app.post("/api/easy-install", json=asked(iso)).json()["uuid"]
    folder = tools_cd.tools_dir(lib_config)
    initrd = folder / f"install-{uuid}.initrd"
    assert initrd.stat().st_mode & 0o077 == 0
    assert b"passwd/username string lab\n" in initrd.read_bytes()
    assert [d.path for d in fake.isos.cdroms(uuid)] == [str(iso)]
    fake.vms.power(uuid, "poweroff")

    def away(_uuid: str) -> None:
        raise Failed("libvirt.unreachable", "the connection was cut")

    with monkeypatch.context() as cut:
        cut.setattr(fake.isos, "cdroms", away)
        easy_install.finish(fake, lib_config, lambda _uuid: None)
    assert initrd.exists(), "the CD is still in: it is for the next time"
    easy_install.finish(fake, lib_config, lambda _uuid: None)
    assert list(folder.glob("install-*")) == []
    assert [d.path for d in fake.isos.cdroms(uuid)] == [None]


@needs_xorriso
def test_fedora_needs_a_network(
    app: TestClient, fake: FakeBackend, lib_config: Config, tmp_path: Path
) -> None:
    label = "Fedora-S-dvd-x86_64-44"
    iso = linux_iso(tmp_path, label, ("images/pxeboot/vmlinuz", "images/pxeboot/initrd.img"))
    refused = app.post("/api/easy-install", json=asked(iso))
    assert refused.json()["error"]["code"] == "easy.needs_network"
    assert fake.vms.summaries() == []
    made = app.post("/api/easy-install", json=asked(iso, network="default"))
    assert made.status_code == 201, made.text
    cd = tools_cd.tools_dir(lib_config) / f"install-{made.json()['uuid']}.iso"
    assert cd.read_bytes()[16 * 2048 + 40 :].startswith(b"OEMDRV ")
    assert b"user --name=lab " in cd.read_bytes()


@needs_xorriso
@pytest.mark.parametrize(
    "label", ["Debian 11.9.0 amd64 n", "Debian 13.7.0 arm64 n", "Fedora-WS-Live-44"]
)
def test_other_linux_images_are_refused(tmp_path: Path, label: str) -> None:
    with pytest.raises(ApiException) as refused:
        install_media.read_media(linux_iso(tmp_path, label))
    assert refused.value.code == "easy.unknown_media"


@needs_xorriso
def test_windows_is_started_with_its_answers(
    app: TestClient, fake: FakeBackend, lib_config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(easy_install, "KEY_EVERY_S", 0.01)
    monkeypatch.setattr(easy_install, "KEY_S", 0.2)
    pressed: list[str] = []
    monkeypatch.setattr(fake.vms, "press_enter", pressed.append)
    library = lib_config.iso_libraries[0].path
    iso = windows_iso(library / "w.iso", f"<WIM>{image(1, 'Pro')}</WIM>")
    refused = app.post("/api/easy-install", json=asked(iso, edition=4))
    assert refused.json()["error"]["code"] == "easy.bad_edition"
    assert fake.vms.summaries() == []
    made = app.post("/api/easy-install", json=asked(iso))
    assert made.status_code == 201, made.text
    uuid = made.json()["uuid"]
    end = time.monotonic() + 5
    while not pressed and time.monotonic() < end:
        time.sleep(0.01)
    assert pressed[0] == uuid
    # Deleted before its end: nothing with the password stays.
    fake.vms.power(uuid, "poweroff")
    fake.state.vms.pop(uuid)
    easy_install.finish(fake, lib_config, lambda _uuid: None)
    assert list(tools_cd.tools_dir(lib_config).glob("install-*")) == []


def test_only_the_iso_libraries_are_read(app: TestClient, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.iso"
    outside.write_bytes(b"")
    for answer in (
        app.get("/api/easy-install/media", params={"iso": str(outside)}),
        app.post("/api/easy-install", json=asked(outside)),
    ):
        assert answer.status_code == 403


def test_the_password_is_not_repeated_in_an_error(app: TestClient, tmp_path: Path) -> None:
    answer = app.post("/api/easy-install", json=asked(tmp_path / "x.iso", vcpus=0))
    assert answer.status_code == 422
    assert PASSWORD not in answer.text
