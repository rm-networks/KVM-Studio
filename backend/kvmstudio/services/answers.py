"""The files that answer the questions of an installer.

autounattend.xml for Windows, autoinstall for Ubuntu, a preseed for Debian, a
kickstart for Fedora. They hold the password the person chose, hashed for Linux;
Windows only takes it as it is.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from xml.etree.ElementTree import Element, SubElement

from ..errors import ApiException
from .install_media import LINUX


@dataclass(frozen=True, slots=True)
class Region:
    """Formats, keyboard and time of a place, as each system names them."""

    windows_keyboard: str
    windows_time: str
    layout: str
    variant: str = ""


REGIONS: dict[str, Region] = {
    "en-US": Region("0409:00000409", "Eastern Standard Time", "us"),
    "en-GB": Region("0809:00000809", "GMT Standard Time", "gb"),
    "fr-FR": Region("040c:0000040c", "Romance Standard Time", "fr"),
    "fr-BE": Region("080c:0000080c", "Romance Standard Time", "be"),
    "fr-CA": Region("0c0c:00001009", "Eastern Standard Time", "ca"),
    "fr-CH": Region("100c:0000100c", "W. Europe Standard Time", "ch", "fr"),
    "de-DE": Region("0407:00000407", "W. Europe Standard Time", "de"),
    "de-CH": Region("0807:00000807", "W. Europe Standard Time", "ch"),
    "es-ES": Region("0c0a:0000040a", "Romance Standard Time", "es"),
    "it-IT": Region("0410:00000410", "W. Europe Standard Time", "it"),
    "nl-NL": Region("0413:00020409", "W. Europe Standard Time", "us", "intl"),
    "pt-PT": Region("0816:00000816", "GMT Standard Time", "pt"),
    "pt-BR": Region("0416:00000416", "E. South America Standard Time", "br"),
}


@dataclass(frozen=True, slots=True)
class Answers:
    user: str
    password: str
    computer: str
    region: str
    # Windows: which image of the media, in which language, and its product key.
    edition: int = 1
    media_language: str = "en-US"
    product_key: str = ""
    uefi: bool = True
    # Linux.
    ssh: bool = False
    time_zone: str = "Etc/UTC"


_LINUX_USER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_WINDOWS_USER = re.compile(r"^[^\"/\\\[\]:;|=,+*?<>@%\x00-\x1f]{1,20}$")
_KEY = re.compile(r"^[A-Z0-9]{5}(-[A-Z0-9]{5}){4}$")
# Accounts and groups these systems already have, or keep for themselves.
_KEPT = """
root daemon bin sys sync games man lp mail news uucp proxy www-data backup list irc nobody adm
tty disk kmem dialout fax voice cdrom floppy tape sudo audio dip operator src shadow utmp video
sasl plugdev staff users nogroup admin ubuntu bind crontab dhcp dnsmasq ftp fuse input kvm
messagebus netdev render ssh sshd ssl-cert syslog wheel mem shutdown halt lock dbus tss polkitd
chrony rpc sssd cockpit-ws avahi utempter
"""
_TAKEN = frozenset(_KEPT.split())
_TAKEN_WINDOWS = {"administrator", "guest", "defaultaccount", "system", "none"}
_SERVER_LENGTH = 8


def check(answers: Answers, system: str) -> None:
    windows = system not in LINUX
    user = answers.user
    fine = _WINDOWS_USER.fullmatch(user) if windows else _LINUX_USER.fullmatch(user)
    taken = user.lower() in (_TAKEN_WINDOWS if windows else _TAKEN)
    if not fine or taken or user != user.strip(" ."):
        raise ApiException(422, "easy.bad_user", f"invalid account name: {user}")
    password = answers.password
    if not password or not password.isprintable():
        raise ApiException(422, "easy.bad_password", "empty, or with characters nobody types")
    if system == "windows-server" and not _strong(password, user):
        raise ApiException(422, "easy.weak_password", "Windows Server refuses this password")
    if answers.region not in REGIONS:
        raise ApiException(422, "easy.bad_region", f"unknown region: {answers.region}")
    if answers.product_key and not _KEY.fullmatch(answers.product_key):
        raise ApiException(422, "easy.bad_key", "a product key is five groups of five characters")


def _strong(password: str, user: str) -> bool:
    """What Windows Server asks for: three kinds of characters, and not the name."""
    kinds = [
        any(c.islower() for c in password),
        any(c.isupper() for c in password),
        any(c.isdigit() for c in password),
        any(not c.isalnum() for c in password),
    ]
    named = len(user) > 2 and user.lower() in password.lower()
    return len(password) >= _SERVER_LENGTH and sum(kinds) >= 3 and not named


def computer_name(name: str) -> str:
    """The name of a VM, as a computer may be called on a network."""
    kept = re.sub(r"[^A-Za-z0-9]+", "-", name)[:15].strip("-")
    return kept if re.search(r"[A-Za-z]", kept) else f"vm-{kept}"[:15].strip("-")


def host_time_zone() -> str:
    """ "Europe/Paris", when this computer says it."""
    place = str(Path("/etc/localtime").resolve())
    _, found, zone = place.partition("/zoneinfo/")
    return zone if found and re.fullmatch(r"[A-Za-z0-9_+/-]+", zone) else "Etc/UTC"


# Linux


def _locale(answers: Answers) -> str:
    return f"{answers.region.replace('-', '_')}.UTF-8"


def ubuntu(answers: Answers) -> dict[str, str]:
    """The files of the NoCloud source of cloud-init. JSON is also YAML."""
    region = REGIONS[answers.region]
    install = {
        "version": 1,
        "locale": _locale(answers),
        "keyboard": {"layout": region.layout, "variant": region.variant},
        "timezone": answers.time_zone,
        "identity": {
            "hostname": answers.computer.lower(),
            "username": answers.user,
            "password": sha512_crypt(answers.password),
        },
        "ssh": {"install-server": answers.ssh, "allow-pw": answers.ssh},
        "storage": {"layout": {"name": "direct"}},
        # At its first start: without a network, the installation still ends well.
        "user-data": {"packages": ["qemu-guest-agent"]},
        "shutdown": "poweroff",
    }
    text = json.dumps({"autoinstall": install}, indent=2, ensure_ascii=False)
    return {"user-data": f"#cloud-config\n{text}\n", "meta-data": ""}


# What its installer is told when it reaches the Internet: until then it makes do with its CD,
# rather than ask what to do of a network that leads nowhere. A busy computer answers late:
# without the second try, the guest agent was missing.
_DEBIAN_ONLINE = (
    "for try in 1 2 3; do "
    "if wget -q -T 20 -O /dev/null http://deb.debian.org/debian/dists/stable/Release; then "
    "debconf-set netcfg/dhcp_options 'Retry network autoconfiguration'; "
    "debconf-set pkgsel/include '{packages}'; break; fi; sleep 10; done"
)


def debian(answers: Answers, *, network: bool) -> str:
    """The preseed."""
    region = REGIONS[answers.region]
    # The installer has a list of its own, and takes "us" without a word for one that is not in it.
    keymap = {("ch", "fr"): "ch(fr)", ("fr", ""): "fr(latin9)"}.get(
        (region.layout, region.variant), region.layout
    )
    late = f"sed -i 's/^XKBVARIANT=.*/XKBVARIANT={region.variant}/' /target/etc/default/keyboard"
    ssh = ["openssh-server"] if answers.ssh else []
    online = _DEBIAN_ONLINE.format(packages=" ".join([*ssh, "qemu-guest-agent"]))
    asked = {
        "debian-installer/locale": ("string", _locale(answers)),
        "keyboard-configuration/xkb-keymap": ("select", keymap),
        "netcfg/enable": ("boolean", _yes(network)),
        "netcfg/choose_interface": ("select", "auto"),
        "netcfg/hostname": ("string", answers.computer.lower()),
        "netcfg/get_hostname": ("string", answers.computer.lower()),
        "netcfg/get_domain": ("string", ""),
        # No answer from a DHCP server: it goes on with what the CD holds.
        "netcfg/dhcp_timeout": ("string", "60"),
        "netcfg/dhcp_failed": ("note", ""),
        "netcfg/no_default_route": ("boolean", "true"),
        "netcfg/get_nameservers": ("string", ""),
        "netcfg/dhcp_options": ("select", "Do not configure the network at this time"),
        "hw-detect/load_firmware": ("boolean", "false"),
        "passwd/root-login": ("boolean", "false"),
        "passwd/user-fullname": ("string", answers.user),
        "passwd/username": ("string", answers.user),
        "passwd/user-password-crypted": ("password", sha512_crypt(answers.password)),
        "clock-setup/utc": ("boolean", "true"),
        "time/zone": ("string", answers.time_zone),
        "partman-auto/method": ("string", "regular"),
        "partman-auto/choose_recipe": ("select", "atomic"),
        "partman-partitioning/confirm_write_new_label": ("boolean", "true"),
        "partman/choose_partition": ("select", "finish"),
        "partman/confirm": ("boolean", "true"),
        "partman/confirm_nooverwrite": ("boolean", "true"),
        "apt-setup/cdrom/set-first": ("boolean", "false"),
        "apt-setup/use_mirror": ("boolean", _yes(network)),
        "apt-setup/no_mirror": ("boolean", "true"),
        "mirror/country": ("string", "manual"),
        "mirror/http/hostname": ("string", "deb.debian.org"),
        "mirror/http/directory": ("string", "/debian"),
        "mirror/http/proxy": ("string", ""),
        "popularity-contest/participate": ("boolean", "false"),
        "partman/early_command": ("string", online if network else ""),
        # Its CD holds this one, but not the task it belongs to.
        "pkgsel/include": ("string", " ".join(ssh)),
        "tasksel/first": ("multiselect", "standard"),
        "grub-installer/only_debian": ("boolean", "true"),
        "grub-installer/bootdev": ("string", "default"),
        # Also where a firmware without its variables looks.
        "grub-installer/force-efi-extra-removable": ("boolean", "true"),
        "finish-install/reboot_in_progress": ("note", ""),
        "debian-installer/exit/poweroff": ("boolean", "true"),
        "preseed/late_command": ("string", late),
    }
    owners = {"tasksel/first": "tasksel", "popularity-contest/participate": "popularity-contest"}
    return "".join(
        f"{owners.get(name, 'd-i')} {name} {kind} {value}\n"
        for name, (kind, value) in asked.items()
    )


def _yes(value: bool) -> str:
    return "true" if value else "false"


FEDORA_LABEL = "OEMDRV"


def fedora(answers: Answers) -> dict[str, str]:
    """The kickstart, on a CD whose name the installer knows."""
    region = REGIONS[answers.region]
    layout = f"{region.layout} ({region.variant})" if region.variant else region.layout
    lines = [
        "poweroff",
        f"lang {_locale(answers)}",
        f"keyboard --xlayouts='{layout}'",
        f"timezone {answers.time_zone} --utc",
        f"network --bootproto=dhcp --activate --hostname={answers.computer.lower()}",
        "rootpw --lock",
        f"user --name={answers.user} --groups=wheel --iscrypted"
        f" --password={sha512_crypt(answers.password)}",
        "zerombr",
        "clearpart --all --initlabel",
        "autopart",
        "firstboot --disable",
        "services --enabled=sshd" if answers.ssh else "services --disabled=sshd",
        "%packages",
        "@^server-product-environment",
        "qemu-guest-agent",
        "%end",
    ]
    return {"ks.cfg": "\n".join(lines) + "\n"}


def add_to_initrd(initrd: Path, name: str, text: str) -> None:
    """One more file at the top of the memory a kernel starts with: archives follow each other."""

    def entry(name: str, data: bytes, mode: int) -> bytes:
        named = name.encode() + b"\0"
        numbers = (1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(named), 0)
        head = b"070701" + "".join(f"{number:08X}" for number in numbers).encode() + named
        return b"".join(part + bytes(-len(part) % 4) for part in (head, data))

    archive = entry(name, text.encode(), 0o100600) + entry("TRAILER!!!", b"", 0)
    initrd.chmod(0o600)
    with initrd.open("ab") as file:
        file.write(bytes(-initrd.stat().st_size % 4) + archive)


_CRYPT = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def sha512_crypt(password: str, salt: str | None = None) -> str:
    """The "$6$" hash of /etc/shadow, which Python no longer makes since 3.13."""
    salt = salt or "".join(secrets.choice(_CRYPT) for _ in range(16))
    key, grain, size = password.encode(), salt.encode(), 64

    def repeated(block: bytes, length: int) -> bytes:
        return (block * (length // len(block) + 1))[:length] if length else b""

    other = hashlib.sha512(key + grain + key).digest()
    mixed = key + grain + repeated(other, len(key))
    bits = len(key)
    while bits:
        mixed += other if bits & 1 else key
        bits >>= 1
    digest = hashlib.sha512(mixed).digest()
    p = repeated(hashlib.sha512(key * len(key)).digest(), len(key))
    s = repeated(hashlib.sha512(grain * (16 + digest[0])).digest(), len(grain))
    for turn in range(5000):
        data = p if turn & 1 else digest
        data += s if turn % 3 else b""
        data += p if turn % 7 else b""
        data += digest if turn & 1 else p
        digest = hashlib.sha512(data).digest()

    def coded(value: int, length: int) -> str:
        return "".join(_CRYPT[value >> 6 * i & 63] for i in range(length))

    text, a, b, c = "", 0, 21, 42
    for _ in range(21):
        text += coded(digest[a] << 16 | digest[b] << 8 | digest[c], 4)
        a, b, c = b + 1, c + 1, a + 1
    return f"$6${salt}${text}{coded(digest[size - 1], 2)}"


# Windows

_NS = "urn:schemas-microsoft-com:unattend"
_WCM = "http://schemas.microsoft.com/WMIConfig/2002/State"
SETUP_SCRIPT = "kvmstudio-setup.cmd"
# Run once, at the end. Windows opens the session once more than LogonCount says, without
# asking for the password: the script puts an end to that. It also keeps a copy of the answers
# that any account can read, passwords included. The VM powers off to say that the installation
# is over.
_SCRIPT = """@echo off
if exist "%~d0\\virtio-win-guest-tools.exe" start "" /wait "%~d0\\virtio-win-guest-tools.exe" /install /quiet /norestart
set winlogon="HKLM\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon"
reg add %winlogon% /v AutoAdminLogon /t REG_SZ /d 0 /f
reg delete %winlogon% /v AutoLogonCount /f
reg delete %winlogon% /v DefaultPassword /f
del /f /q "%SystemRoot%\\Panther\\unattend-original.xml"
shutdown /s /t 5
"""  # noqa: E501
_LETTERS = "D E F G H"


def windows(answers: Answers, *, server: bool) -> dict[str, str]:
    ElementTree.register_namespace("", _NS)
    ElementTree.register_namespace("wcm", _WCM)
    root = Element(f"{{{_NS}}}unattend")
    region = REGIONS[answers.region]

    start = _settings(root, "windowsPE")
    language = _component(start, "Microsoft-Windows-International-Core-WinPE")
    _put(SubElement(language, f"{{{_NS}}}SetupUILanguage"), UILanguage=answers.media_language)
    _languages(language, answers)
    setup = _component(start, "Microsoft-Windows-Setup")
    disk_part = _disk(setup, answers.uefi)
    target = _path(setup, "ImageInstall", "OSImage")
    _put(_item(_path(target, "InstallFrom"), "MetaData"),
         Key="/IMAGE/INDEX", Value=str(answers.edition))  # fmt: skip
    _put(_path(target, "InstallTo"), DiskID="0", PartitionID=str(disk_part))
    person = _path(setup, "UserData")
    _put(person, AcceptEula="true")
    key = _path(person, "ProductKey")
    if answers.product_key:
        _put(key, Key=answers.product_key)
    _put(key, WillShowUI="OnError")

    shell = _component(_settings(root, "specialize"), "Microsoft-Windows-Shell-Setup")
    _put(shell, ComputerName=answers.computer, TimeZone=region.windows_time)

    first = _settings(root, "oobeSystem")
    _languages(_component(first, "Microsoft-Windows-International-Core"), answers)
    shell = _component(first, "Microsoft-Windows-Shell-Setup")
    _put(_path(shell, "OOBE"), HideEULAPage="true", HideOnlineAccountScreens="true",
         HideWirelessSetupInOOBE="true", ProtectYourPC="3")  # fmt: skip
    accounts = _path(shell, "UserAccounts")
    if server:
        _password(accounts, "AdministratorPassword", answers.password)
    account = _item(_path(accounts, "LocalAccounts"), "LocalAccount")
    _password(account, "Password", answers.password)
    _put(account, Group="Administrators", Name=answers.user, DisplayName=answers.user)
    logon = _path(shell, "AutoLogon")
    _password(logon, "Password", answers.password)
    _put(logon, Enabled="true", LogonCount="1", Username=answers.user)
    command = _item(_path(shell, "FirstLogonCommands"), "SynchronousCommand")
    look = f"for %d in ({_LETTERS}) do if exist %d:\\{SETUP_SCRIPT} %d:\\{SETUP_SCRIPT}"
    _put(command, Order="1", CommandLine=f'cmd /c "{look}"')

    text = ElementTree.tostring(root, encoding="unicode")
    return {
        "autounattend.xml": f'<?xml version="1.0" encoding="utf-8"?>\n{text}\n',
        SETUP_SCRIPT: _SCRIPT.replace("\n", "\r\n"),
    }


def _path(parent: Element, *tags: str) -> Element:
    for tag in tags:
        parent = SubElement(parent, f"{{{_NS}}}{tag}")
    return parent


def _item(parent: Element, tag: str) -> Element:
    return SubElement(parent, f"{{{_NS}}}{tag}", {f"{{{_WCM}}}action": "add"})


def _put(parent: Element, **values: str) -> None:
    for tag, value in values.items():
        SubElement(parent, f"{{{_NS}}}{tag}").text = value


def _settings(root: Element, step: str) -> Element:
    return SubElement(root, f"{{{_NS}}}settings", {"pass": step})


def _component(settings: Element, name: str) -> Element:
    return SubElement(settings, f"{{{_NS}}}component", {
        "name": name, "processorArchitecture": "amd64", "publicKeyToken": "31bf3856ad364e35",
        "language": "neutral", "versionScope": "nonSxS",
    })  # fmt: skip


def _languages(component: Element, answers: Answers) -> None:
    _put(
        component,
        InputLocale=REGIONS[answers.region].windows_keyboard,
        SystemLocale=answers.region,
        UILanguage=answers.media_language,
        UserLocale=answers.region,
    )


def _password(parent: Element, tag: str, password: str) -> None:
    # Coded, not hidden: Windows only spares it from being read at a glance.
    coded = base64.b64encode(f"{password}{tag}".encode("utf-16-le")).decode()
    _put(_path(parent, tag), Value=coded, PlainText="false")


def _disk(setup: Element, uefi: bool) -> int:
    """The whole disk of the VM, which is new; the number of the partition of Windows."""
    disk = _item(_path(setup, "DiskConfiguration"), "Disk")
    _put(disk, DiskID="0", WillWipeDisk="true")
    made, changed = _path(disk, "CreatePartitions"), _path(disk, "ModifyPartitions")
    if not uefi:
        _put(_item(made, "CreatePartition"), Order="1", Type="Primary", Extend="true")
        _put(_item(changed, "ModifyPartition"), Order="1", PartitionID="1", Active="true",
             Format="NTFS", Label="Windows", Letter="C")  # fmt: skip
        return 1
    for order, (kind, size) in enumerate((("EFI", "260"), ("MSR", "16"), ("Primary", "")), 1):
        part = _item(made, "CreatePartition")
        _put(part, Order=str(order), Type=kind)
        _put(part, **({"Size": size} if size else {"Extend": "true"}))
    _put(_item(changed, "ModifyPartition"), Order="1", PartitionID="1", Format="FAT32",
         Label="System")  # fmt: skip
    _put(_item(changed, "ModifyPartition"), Order="2", PartitionID="3", Format="NTFS",
         Label="Windows", Letter="C")  # fmt: skip
    return 3
