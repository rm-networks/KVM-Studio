"""A small ESXi server: the part of its web services API that KVM Studio calls."""

from __future__ import annotations

import hashlib
import shlex
import ssl
import subprocess
import threading
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from xml.sax.saxutils import escape

GIB = 1024**3
PASSWORD = "lab & <secret>"
_ENVELOPE = (
    '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><s:Body>%s</s:Body></s:Envelope>'
)
_HOST = {
    "name": "esxi",
    "summary": "<config><product><version>9.0.0</version></product></config><hardware>"
    f"<cpuModel>Xeon</cpuModel><cpuMhz>2000</cpuMhz><numCpuCores>4</numCpuCores>"
    f"<numCpuThreads>8</numCpuThreads><memorySize>{16 * GIB}</memorySize></hardware><quickStats>"
    "<overallCpuUsage>2000</overallCpuUsage><overallMemoryUsage>1024</overallMemoryUsage>"
    "<uptime>60</uptime></quickStats>",
    "summary.hardware": f"<numCpuThreads>8</numCpuThreads><memorySize>{16 * GIB}</memorySize>",
}


class Fault(Exception):
    def __init__(self, kind: str) -> None:
        self.kind = kind


class FakeGuest:
    """The tools of the guest of every VM: the guest is this computer."""

    USER = "lea"

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._codes: dict[str, int] = {}
        self._made = 0
        # Files on their way, by the number of their address.
        self.ways: dict[str, str] = {}
        self.sent: list[int] = []
        self.rights: list[str] = []
        # Nobody signed in on the screen, or the session is locked.
        self.locked = False

    def answer(self, method: str, args: ET.Element) -> str:
        def arg(path: str) -> str:
            return args.findtext(path) or ""

        if (arg("auth/username"), arg("auth/password")) != (self.USER, PASSWORD):
            if arg("auth/interactiveSession") == "true":
                raise Fault("GuestPermissionDenied")  # as the real one says
            raise Fault("InvalidGuestLogin")
        if arg("auth/interactiveSession") == "true" and self.locked:
            raise Fault("GuestPermissionDenied")
        if method == "ListFilesInGuest":
            if not Path(arg("filePath")).exists():
                raise Fault("FileNotFound")
        elif method == "CreateTemporaryFileInGuest":
            self._made += 1
            path = self._folder / f"out-{self._made}"
            path.touch()
            return f"<returnval>{path}</returnval>"
        elif method == "DeleteFileInGuest":
            Path(arg("filePath")).unlink()
        elif method == "StartProgramInGuest":
            command = [arg("spec/programPath"), *shlex.split(arg("spec/arguments"))]
            pid = str(len(self._codes) + 100)
            self._codes[pid] = subprocess.run(command, check=False).returncode  # noqa: S603
            return f"<returnval>{pid}</returnval>"
        elif method == "ListProcessesInGuest":
            code = self._codes[arg("pids")]
            return f"<returnval><exitCode>{code}</exitCode></returnval>"
        else:
            way = f"/guestFile/{len(self.ways)}"
            self.ways[way] = arg("guestFilePath")
            if method == "InitiateFileTransferToGuest":
                self.sent.append(int(arg("fileSize")))
                self.rights.append(arg("fileAttributes/permissions"))
                return f"<returnval>https://*{way}?token=1</returnval>"
            return f"<returnval><url>https://*{way}?token=1</url></returnval>"
        return ""


class FakeEsxi:
    def __init__(self, folder: Path) -> None:
        from kvmstudio.tls import ensure_certificate

        self.cert, key = ensure_certificate(["127.0.0.1"], folder)
        self.api_type = "HostAgent"
        # What it says of its datastore until it is asked to look again.
        self.free = 90 * GIB
        self.sessions: set[str] = set()
        self.guest = FakeGuest(folder)
        self.calls: list[str] = []
        # Method -> the fault it answers with, once.
        self.faults: dict[str, str] = {}
        self.vms: dict[int, dict[str, Any]] = {}
        self.files: dict[str, bytes] = {}
        self.folders: list[str] = []
        # Bytes after which files are cut on their way, one after the other.
        self.cuts: list[int] = []
        # Leases by identifier: the VM, "open", "complete" or "aborted".
        self.leases: dict[str, dict[str, Any]] = {}
        # Says another checksum than the one of what went through.
        self.wrong_sum = False
        self.groups: dict[str, tuple[str, int]] = {
            "Management Network": ("vSwitch0", 0),
            "VM Network": ("vSwitch0", 0),
        }
        self.collectors: list[str] = []
        self.events = [
            (1, "root", "<vm><name>web</name></vm>", "web is powered on"),
            (3, "vpxuser", "", "User vpxuser logged in"),
            (2, "root", "", "User root logged in"),
        ]
        self.switches = ["vSwitch0"]
        self._results: list[tuple[str, str]] = []
        # How far the tasks are (in %) while they run.
        self.progress: int | None = None
        self._keys = 4000
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, key)
        server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        server.socket = context.wrap_socket(server.socket, server_side=True)
        self.server = server
        self.port = int(server.server_address[1])
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def add(self, vmid: int, name: str, state: str = "poweredOff") -> None:
        self.vms[vmid] = {"name": name, "state": state, "cpus": 2, "cores": 1, "memory": 1024,
                          "notes": "", "guest": "", "firmware": "efi",
                          "version": "v1", "devices": [], "snapshots": []}  # fmt: skip

    # What each method answers: the inside of <Response>.

    def answer(self, method: str, target: str, args: ET.Element) -> str:
        def arg(path: str) -> str:
            return args.findtext(path) or ""

        if method == "AddPortGroup":
            self.groups[arg("portgrp/name")] = (
                arg("portgrp/vswitchName"),
                int(arg("portgrp/vlanId")),
            )
        elif method == "UpdatePortGroup":
            self.groups[arg("pgName")] = (arg("portgrp/vswitchName"), int(arg("portgrp/vlanId")))
        elif method == "RemovePortGroup":
            del self.groups[arg("pgName")]
        elif method == "AddVirtualSwitch":
            self.switches.append(arg("vswitchName"))
        elif method == "RemoveVirtualSwitch":
            self.switches.remove(arg("vswitchName"))
        elif method == "RefreshDatastore":
            self.free = 60 * GIB
        elif method == "AcquireTicket":
            return "<returnval><ticket>t1</ticket></returnval>"
        elif "InGuest" in method or method.endswith(("ToGuest", "FromGuest")):
            return self.guest.answer(method, args)
        elif method == "RetrievePropertiesEx":
            return self._read(args)
        elif method == "CreateCollectorForEvents":
            self.collectors.append("collector-1")
            return "<returnval>collector-1</returnval>"
        elif method == "DestroyCollector":
            self.collectors.remove(target)
        elif method == "MakeDirectory":
            self.folders.append(arg("name").removeprefix("[ds 1] "))
        elif method == "ExportVm":
            lease = f"lease-{len(self.leases)}"
            self.leases[lease] = {"vmid": int(target), "state": "open"}
            return f"<returnval>{lease}</returnval>"
        elif method == "HttpNfcLeaseGetManifest":
            vmid = self.leases[target]["vmid"]
            return "".join(
                f"<returnval><key>{key}</key><sha1>{self._sum(path)}</sha1></returnval>"
                for key, path in self._urls(vmid)
            )
        elif method == "HttpNfcLeaseAbort":
            self.leases[target]["state"] = "aborted"
        elif method == "HttpNfcLeaseComplete":
            self.leases[target]["state"] = "complete"
        elif method.endswith("_Task"):
            try:
                self._results.append((self._task(method, target, args), ""))
            except Fault as exc:
                self._results.append(("", exc.kind))
            return f'<returnval type="Task">task-{len(self._results) - 1}</returnval>'
        return ""

    def _urls(self, vmid: int) -> list[tuple[str, str]]:
        """Key and path of each disk of a VM."""
        found, controllers = [], {}
        for device in self.vms[vmid]["devices"]:
            kind = device.get("xsi:type", "")
            if kind.endswith("Controller"):
                controllers[device.findtext("key")] = f"{kind}{device.findtext('busNumber')}"
            elif kind == "VirtualDisk":
                at = controllers[device.findtext("controllerKey")]
                unit = device.findtext("unitNumber")
                file = (device.findtext("backing/fileName") or "").removeprefix("[ds 1] ")
                found.append((f"/{vmid}/{at}:{unit}", f"/ha-nfc/{file}"))
        return found

    def _sum(self, path: str) -> str:
        data = b"another" if self.wrong_sum else self.files[path.removeprefix("/ha-nfc/")]
        return hashlib.sha1(data, usedforsecurity=False).hexdigest()

    def _task(self, method: str, target: str, args: ET.Element) -> str:
        if method == "CreateVM_Task":
            vmid = max(self.vms, default=0) + 1
            self.add(vmid, "")
            self._reconfigure(self.vms[vmid], args.find("config"))
            return f'<result type="VirtualMachine">{vmid}</result>'
        if method == "SearchDatastoreSubFolders_Task":
            rows = "".join(
                f"<file><path>{p.rpartition('/')[2]}</path><fileSize>{len(d)}</fileSize></file>"
                for p, d in self.files.items()
            )
            return (
                "<result><HostDatastoreBrowserSearchResults><folderPath>[ds 1] ISO/</folderPath>"
                f"{rows}</HostDatastoreBrowserSearchResults></result>"
            )

        def at(name: str) -> str:
            return (args.findtext(name) or "").removeprefix("[ds 1] ")

        if method == "DeleteDatastoreFile_Task":
            path = at("name")
            if path in self.folders:
                self.folders.remove(path)
                self.files = {p: d for p, d in self.files.items() if not p.startswith(f"{path}/")}
            else:
                del self.files[path]
            return ""
        if method == "CopyVirtualDisk_Task":
            self.files[at("destName")] = self.files[at("sourceName")]
            return ""
        if method == "MoveVirtualDisk_Task":
            self.files[at("destName")] = self.files.pop(at("sourceName"))
            return ""
        if target.startswith("snap-"):
            for vm in self.vms.values():
                if method == "RemoveSnapshot_Task":
                    vm["snapshots"] = [s for s in vm["snapshots"] if f"snap-{s}" != target]
            return ""
        vm = self.vms[int(target)]
        states = {"PowerOnVM_Task": "poweredOn", "PowerOffVM_Task": "poweredOff",
                  "SuspendVM_Task": "suspended"}  # fmt: skip
        if method in states:
            vm["state"] = states[method]
        elif method == "Destroy_Task":
            del self.vms[int(target)]
        elif method == "CreateSnapshot_Task":
            vm["snapshots"].append(args.findtext("name"))
        elif method == "ReconfigVM_Task":
            spec = args.find("spec")
            assert spec is not None
            if spec.findtext("changeVersion") not in (None, vm["version"]):
                raise Fault("ConcurrentAccess")
            self._reconfigure(vm, spec)
        return ""

    def _reconfigure(self, vm: dict[str, Any], spec: ET.Element | None) -> None:
        assert spec is not None
        for key, tag in (
            ("name", "name"),
            ("notes", "annotation"),
            ("guest", "guestId"),
            ("identifier", "instanceUuid"),
            ("firmware", "firmware"),
        ):
            vm[key] = spec.findtext(tag, vm.get(key, ""))
        sizes = {"cpus": "numCPUs", "cores": "numCoresPerSocket", "memory": "memoryMB"}
        for key, tag in sizes.items():
            vm[key] = int(spec.findtext(tag, str(vm[key])))
        given: dict[str, str] = {}  # temporary negative keys -> real ones
        for change in spec.iterfind("deviceChange"):
            device = change.find("device")
            assert device is not None
            number = device.find("key")
            assert number is not None
            if change.findtext("operation") == "add":
                self._keys += 1
                nic = device.find("addressType") is not None
                given[number.text or ""] = str(self._keys if nic else 10000 + self._keys)
                number.text = given[number.text or ""]
                on = device.find("controllerKey")
                if on is not None:
                    on.text = given.get(on.text or "", on.text)
                size = device.find("capacityInKB")
                if size is not None and size.text == "0":  # a disk that exists
                    size.text = "1"
                vm["devices"].append(device)
                continue
            at = next(i for i, d in enumerate(vm["devices"]) if d.findtext("key") == number.text)
            if change.findtext("operation") == "remove":
                vm["erased"] = change.findtext("fileOperation")
                del vm["devices"][at]
            else:
                vm["devices"][at] = device
        vm["version"] += "+"

    def _read(self, args: ET.Element) -> str:
        spec = args.find("specSet")
        assert spec is not None
        kind = spec.findtext("propSet/type")
        target = spec.findtext("objectSet/obj") or ""
        if kind == "VirtualMachine" and target == "ha-host":
            rows = {
                str(vmid): {
                    "summary.config": f"<name>{escape(vm['name'])}</name><template>false</template>"
                    f"<memorySizeMB>{vm['memory']}</memorySizeMB><numCpu>{vm['cpus']}</numCpu>",
                    "runtime.powerState": vm["state"],
                    "config.instanceUuid": vm.get("identifier", ""),
                }
                for vmid, vm in self.vms.items()
            }
        elif kind == "Datastore" and target == "ha-host":
            summary = (
                "<name>ds 1</name><accessible>true</accessible><type>VMFS</type>"
                f"<capacity>{100 * GIB}</capacity><freeSpace>{self.free}</freeSpace>"
            )
            rows = {"ds-1": {"summary": summary}}
        elif kind == "GuestOperationsManager":
            rows = {target: {"processManager": "processes", "fileManager": "files"}}
        elif kind == "Datastore":
            rows = {target: {"browser": "browser-1"}}
        elif kind == "HttpNfcLease":
            vmid = self.leases[target]["vmid"]
            urls = "".join(
                f"<deviceUrl><key>{key}</key><url>https://*{path}</url><disk>true</disk></deviceUrl>"
                for key, path in self._urls(vmid)
            )
            rows = {target: {"state": "ready", "info": f"<entity>{vmid}</entity>{urls}"}}
        elif kind == "EventHistoryCollector":
            rows = {target: {"latestPage": "".join(
                f"<Event><key>{key}</key><createdTime>2026-12-24T00:14:25.718966Z</createdTime>"
                f"<userName>{user}</userName>{vm}<fullFormattedMessage>{said}</fullFormattedMessage>"
                "</Event>"
                for key, user, vm, said in self.events
            )}}  # fmt: skip
        elif kind == "TaskManager":
            rows = {target: {"recentTask": "".join(
                f"<ManagedObjectReference>task-{i}</ManagedObjectReference>"
                for i in range(len(self._results) + 1)  # the last one is forgotten
            )}}  # fmt: skip
        elif kind == "Task" and int(target.removeprefix("task-")) >= len(self._results):
            rows = {}
        elif kind == "Task":
            result, fault = self._results[int(target.removeprefix("task-"))]
            error = f'<error><fault xsi:type="{fault}"/></error>'
            info = (
                f"<key>{target}</key><name>Rename_Task</name><entityName>web</entityName>"
                "<reason><userName>root</userName></reason>"
                "<startTime>2026-12-24T00:14:25Z</startTime>"
            )
            if self.progress is None:
                info += (
                    "<completeTime>2026-12-24T00:14:27Z</completeTime>"
                    f"<state>{'error' if fault else 'success'}</state>{error if fault else result}"
                )
            else:
                info += f"<state>running</state><progress>{self.progress}</progress>"
            rows = {target: {"info": info}}
        elif kind == "VirtualMachine":
            rows = {target: self._vm(self.vms[int(target)])}
        else:
            network = (
                "<vnic><portgroup>Management Network</portgroup></vnic>"
                "<pnic><key>p0</key><device>vmnic0</device></pnic>"
            )
            for name in self.switches:
                out = "<pnic>p0</pnic>" if name == "vSwitch0" else ""
                network += f"<vswitch><name>{name}</name>{out}</vswitch>"
            for name, (switch, vlan) in self.groups.items():
                network += (
                    f"<portgroup><spec><name>{name}</name><vlanId>{vlan}</vlanId>"
                    f"<vswitchName>{switch}</vswitchName></spec></portgroup>"
                )
            rows = {target: {**_HOST, "config.network": network}}
        wanted = {p.text for p in spec.iterfind("propSet/pathSet")}
        return "<returnval>" + "".join(
            f"<objects><obj>{key}</obj>"
            + "".join(
                f"<propSet><name>{n}</name><val>{v}</val></propSet>"
                for n, v in props.items()
                if n in wanted
            )
            + "</objects>"
            for key, props in rows.items()
        ) + "</returnval>"  # fmt: skip

    def _vm(self, vm: dict[str, Any]) -> dict[str, str]:
        devices = "".join(ET.tostring(d, encoding="unicode") for d in vm["devices"])
        config = (
            f"<changeVersion>{vm['version']}</changeVersion><annotation>{vm['notes']}</annotation>"
            f"<guestId>{vm['guest']}</guestId><firmware>{vm['firmware']}</firmware><hardware><numCPU>{vm['cpus']}</numCPU>"
            f"<numCoresPerSocket>{vm['cores']}</numCoresPerSocket>"
            f"<memoryMB>{vm['memory']}</memoryMB>{devices}</hardware>"
        )
        tree = "".join(
            f"<rootSnapshotList><snapshot>snap-{s}</snapshot><name>{s}</name>"
            "<createTime>2026-12-23T20:00:00.5Z</createTime><state>poweredOff</state>"
            "</rootSnapshotList>"
            for s in vm["snapshots"]
        )
        found = {
            "config": config,
            "config.guestId": vm["guest"],
            "guest.guestFamily": "windowsGuest" if vm["guest"].startswith("windows") else "",
            "guest.guestOperationsReady": str(vm["state"] == "poweredOn").lower(),
            "config.files": f"<vmPathName>[ds 1] {vm['name']}/x.vmx</vmPathName>",
        }
        if tree:
            last = vm["snapshots"][-1]
            found["snapshot"] = f"<currentSnapshot>snap-{last}</currentSnapshot>{tree}"
        return found

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def _reply(self, status: int, body: str, cookie: str = "") -> None:
                data = body.encode()
                self.send_response(status)
                if cookie:
                    self.send_header("Set-Cookie", f"{cookie}; Path=/; HttpOnly; Secure")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                root = ET.fromstring(raw)  # noqa: S314
                for node in root.iter():
                    node.tag = node.tag.rpartition("}")[2]
                    for name in [n for n in node.attrib if n.endswith("}type")]:
                        node.set("xsi:type", node.attrib.pop(name))
                call = root.find("Body/*")
                assert call is not None
                method = call.tag
                fake.calls.append(method)
                cookie = ""
                try:
                    if method in fake.faults:
                        raise Fault(fake.faults.pop(method))
                    if method == "RetrieveServiceContent":
                        about = f"<apiType>{fake.api_type}</apiType>"
                        inside = f"<returnval><about>{about}</about></returnval>"
                    elif method == "Login":
                        if call.findtext("password") != PASSWORD:
                            raise Fault("InvalidLogin")
                        cookie = f"vmware_soap_session=s{len(fake.calls)}"
                        fake.sessions.add(cookie)
                        inside = ""
                    elif self.headers.get("Cookie") in fake.sessions:
                        inside = fake.answer(method, call.findtext("_this") or "", call)
                    elif method == "RetrievePropertiesEx":
                        inside = ""  # as the real one does: nothing, not an error
                    else:
                        raise Fault("NotAuthenticated")
                except Fault as exc:
                    fault = (
                        f"<s:Fault><faultstring>refused</faultstring><detail><{exc.kind}Fault "
                        f'xsi:type="{exc.kind}"/></detail></s:Fault>'
                    )
                    self._reply(500, _ENVELOPE % fault)
                    return
                xmlns = 'xmlns="urn:vim25"'
                body = f"<{method}Response {xmlns}>{inside}</{method}Response>"
                self._reply(200, _ENVELOPE % body, cookie)

            def do_GET(self) -> None:
                path = unquote(self.path.partition("?")[0]).split("/", 2)[2]
                way = fake.guest.ways.get(self.path.partition("?")[0])
                data = fake.files.get(path) if way is None else Path(way).read_bytes()
                if data is None or self.headers.get("Cookie") not in fake.sessions:
                    self._reply(404, "")
                    return
                start = int(self.headers.get("Range", "bytes=0-")[6:-1])
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                if fake.cuts:
                    self.wfile.write(data[start : start + fake.cuts.pop(0)])
                    self.connection.close()
                    return
                self.wfile.write(data[start:])

            def do_PUT(self) -> None:
                if fake.cuts:
                    self.rfile.read(fake.cuts.pop(0))
                    self.connection.close()
                    return
                data = self.rfile.read(int(self.headers["Content-Length"]))
                if self.headers.get("Cookie") not in fake.sessions:
                    self._reply(401, "")
                    return
                if way := fake.guest.ways.get(self.path.partition("?")[0]):
                    Path(way).write_bytes(data)
                    self._reply(200, "")
                    return
                assert self.path.endswith("?dcPath=ha-datacenter&dsName=ds+1")
                fake.files[unquote(self.path.partition("?")[0]).removeprefix("/folder/")] = data
                self._reply(201, "")

        return Handler
