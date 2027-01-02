"""A small Proxmox VE server: the part of its HTTPS API that KVM Studio calls."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import ssl
import threading
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

GIB = 1024**3
PASSWORD = "lab secret"
UPID = "UPID:pve:0001:0002:0003:job:100:root@pam:"


# The server gives its reasons in the status line.
REASONS = {
    571: "unable to create VM 101: config file already exists",
    572: "QEMU guest agent is not running",
    573: "Agent error: failed to open file (mode: 'rb'): No such file or directory",
    # Of its web server, in the place of a service that did not answer it.
    596: "Broken pipe",
}


class FakePve:
    def __init__(self, folder: Path) -> None:
        from kvmstudio.tls import ensure_certificate

        self.cert, key = ensure_certificate(["127.0.0.1"], folder)
        self.otp: str | None = None
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.vms: dict[int, dict[str, Any]] = {}
        self.status: dict[int, str] = {}
        # Number -> name and status.
        self.containers: dict[int, tuple[str, str]] = {}
        self.uploads: dict[str, bytes] = {}
        # What the storage "local" says it holds.
        self.volumes: list[dict[str, Any]] = []
        self.content = "images,import,iso"
        self.free = 50 * GIB
        self.task_result = "OK"
        # What the log of a task says, and whether it goes on until it is stopped.
        self.log: list[str] = []
        self.endless = False
        self.options: dict[str, Any] = {}
        # Bumped, every ticket given before is refused.
        self.age = 0
        self.taken: set[int] = set()
        self.networks: dict[str, dict[str, Any]] = {
            "vmbr0": {"type": "bridge", "cidr": "10.0.0.2/24", "bridge_ports": "eno1"},
            "eno1": {"type": "eth"},
        }
        self.changes = ""
        self.lock = threading.Lock()
        self.guest_files: dict[str, bytes] = {}
        self.tasks: list[dict[str, Any]] = []
        # It makes the VM, and its answer comes too late.
        self.late = False
        self.more_storages: list[str] = []
        # Another node of its cluster, and what it says of the way there.
        self.other_node = ""
        self.preconditions: dict[str, Any] = {}
        self.snapshots: list[dict[str, Any]] = [{"name": "current"}]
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

    def add(self, vmid: int, status: str = "stopped", **config: Any) -> None:
        self.vms[vmid] = {
            "name": f"vm{vmid}",
            "memory": "2048",
            "cores": 2,
            "digest": "d1",
            **config,
        }
        self.status[vmid] = status

    def called(self, method: str, path: str) -> list[dict[str, str]]:
        return [f for m, p, f in self.requests if m == method and re.fullmatch(path, p)]

    def answer(self, method: str, path: str, form: dict[str, str]) -> tuple[int, Any]:
        if path == "/access/ticket":
            return self._ticket(form)
        if path == "/cluster/nextid":
            return 200, str(max(self.vms, default=99) + 1)
        if path == "/cluster/status":
            return 200, [{"type": "node", "name": "pve", "local": 1, "ip": "127.0.0.1"}]
        if path == "/nodes":
            others = [{"node": self.other_node, "status": "online"}] if self.other_node else []
            return 200, [{"node": "pve", "status": "online"}, *others]
        if self.other_node and path.startswith(f"/nodes/{self.other_node}/"):
            if path.endswith("/storage"):
                return 200, [{"storage": "fast", "content": "images", "active": 1, "avail": GIB},
                             {"storage": "nas", "content": "iso", "active": 1}]  # fmt: skip
            return 200, []
        if path == "/nodes/pve/status":
            return 200, {
                "cpuinfo": {"cpus": 8, "model": "Xeon"},
                "cpu": 0.25,
                "memory": {"total": 16 * GIB, "used": 4 * GIB},
                "rootfs": {"total": 90 * GIB, "used": 90 * GIB - self.free, "avail": self.free},
                "pveversion": "pve-manager/9.1.2/abc",
                "uptime": 60,
            }
        if path == "/pools" and method == "GET":
            return 200, [{"poolid": "lab"}]
        if path == "/cluster/resources":
            return 200, [{"vmid": i, "name": c["name"], "pool": "lab"}
                         for i, c in self.vms.items()]  # fmt: skip
        if path == "/access/users" and method == "GET":
            return 200, [{"userid": "root@pam", "enable": 1}, {"userid": "lea@pve", "enable": 0}]
        if path == "/access/roles":
            return 200, [{"roleid": "PVEVMUser"}, {"roleid": "Administrator"}]
        if path == "/access/acl" and method == "GET":
            return 200, [{"path": "/pool/lab", "type": "user", "ugid": "lea@pve",
                          "roleid": "PVEVMUser", "propagate": 1}]  # fmt: skip
        if path == "/pools" or path.startswith("/access/"):
            return 200, None
        if path == "/nodes/pve/capabilities/qemu/cpu":
            return 200, [{"name": "host"}]
        if path.startswith("/nodes/pve/network"):
            return self._network(method, path.removeprefix("/nodes/pve/network").strip("/"), form)
        if path in ("/nodes/pve/termproxy", "/nodes/pve/qemu/100/termproxy"):
            return 200, {"port": "5901", "ticket": "PVEVNC:t", "user": "root@pam"}
        if path == "/storage/local":
            if method == "PUT":
                self.content = form["content"]
            return 200, {"content": self.content, "digest": "s1"}
        if path.endswith("/download-url"):
            return 200, UPID
        if path == "/nodes/pve/storage":
            # In any order, as the real one does.
            self.more_storages.reverse()
            return 200, [*({"storage": name, "active": 1, "content": "backup"}
                           for name in self.more_storages),
                         {"storage": "local", "content": self.content, "active": 1,
                          "avail": self.free, "total": 90 * GIB}]  # fmt: skip
        if path.startswith("/nodes/pve/journal"):
            return 200, ["s=first", "pvedaemon: one", "pvedaemon: two", "s=last"]
        if path == "/nodes/pve/tasks":
            return 200, self.tasks
        if path == "/cluster/options":
            return 200, self.options
        if path.startswith("/nodes/pve/tasks/") and path.endswith("/log"):
            start, limit = int(form.get("start", 0)), int(form["limit"])
            rows = [{"n": i + 1, "t": line} for i, line in enumerate(self.log)]
            return 200, rows[start : start + limit]
        if path.startswith("/nodes/pve/tasks/"):
            if method == "DELETE":
                self.endless, self.task_result = False, "interrupted by signal"
            if self.endless:
                return 200, {"status": "running"}
            return 200, {"status": "stopped", "exitstatus": self.task_result}
        if path.startswith("/nodes/pve/storage/local/content"):
            return self._content(method, path, form)
        if path == "/nodes/pve/qemu" and method == "GET":
            return 200, [
                {
                    "vmid": i,
                    "name": c["name"],
                    "cpus": 2,
                    "status": self.status[i],
                    "maxmem": 2 * GIB,
                    "template": c.get("template", 0),
                    **{k: c[k] for k in ("lock", "tags") if k in c},
                }
                for i, c in self.vms.items()
            ]
        if path == "/nodes/pve/lxc":
            return 200, [
                {"vmid": i, "name": n, "status": s, "cpus": 1, "maxmem": GIB // 2}
                for i, (n, s) in self.containers.items()
            ]
        if re.fullmatch(r"/nodes/pve/lxc/\d+/termproxy", path):
            return 200, {"port": "5902", "ticket": "PVEVNC:c", "user": "root@pam"}
        if match := re.fullmatch(r"/nodes/pve/lxc/(\d+)/snapshot(?:/([^/]+))?.*", path):
            return self._snapshot(method, match[2] or "", form)
        if re.fullmatch(r"/nodes/pve/lxc/\d+(/status/\w+)?", path):
            return 200, UPID
        if path == "/nodes/pve/qemu":
            if int(form["vmid"]) in self.taken:
                self.taken.remove(int(form["vmid"]))
                self.add(int(form["vmid"]))
                return 571, None
            self.add(int(form["vmid"]), **{k: v for k, v in form.items() if k != "vmid"})
            if self.late:
                self.tasks.append({"upid": UPID, "type": "qmcreate"})
                return 596, None
            return 200, UPID
        if match := re.fullmatch(r"/nodes/pve/qemu/(\d+)(/.*)?", path):
            return self._vm(method, int(match[1]), match[2] or "", form)
        return 501, None

    def _network(self, method: str, name: str, form: dict[str, str]) -> tuple[int, Any]:
        if method == "GET":
            return 200, [
                {"iface": i, "active": 1, "autostart": 1, **n}
                for i, n in self.networks.items()
                if form.get("type") != "any_bridge" or n["type"] == "bridge"
            ]
        self.changes = "" if not name and method != "POST" else "+changed"
        if method == "POST":
            self.networks[form.pop("iface")] = form
        elif method == "DELETE" and name:
            del self.networks[name]
        elif name:
            for key in form.pop("delete", "").split(","):
                self.networks[name].pop(key, None)
            self.networks[name].update(form)
        return 200, None

    def _ticket(self, form: dict[str, str]) -> tuple[int, Any]:
        given = {"ticket": f"PVE:root@pam:{self.age}/+=", "CSRFPreventionToken": "csrf"}
        if "tfa-challenge" in form:
            return (200, given) if form["password"] == f"totp:{self.otp}" else (401, None)
        if form["password"] not in (PASSWORD, given["ticket"]):
            return 401, None
        if self.otp and form["password"] == PASSWORD:
            return 200, {"NeedTFA": 1, "ticket": "PVE:!tfa!challenge"}
        return 200, given

    def _content(self, method: str, path: str, form: dict[str, str]) -> tuple[int, Any]:
        if method == "DELETE":
            self.uploads.pop(unquote(path.rpartition("/content/")[2]))
            return 200, UPID
        if content := form.get("content"):
            sent = [{"volid": v} for v in self.uploads if v.startswith(f"local:{content}/")]
            return 200, [{"volid": "local:iso/debian.iso"}, *sent] if content == "iso" else sent
        if "vmid" not in form:
            return 200, self.volumes
        volumes = [
            str(v).split(",")[0]
            for v in self.vms[int(form["vmid"])].values()
            if str(v).startswith("local:")
        ]
        return 200, [{"volid": v, "format": "qcow2", "size": GIB, "used": 4096} for v in volumes]

    @staticmethod
    def _configure(config: dict[str, Any], form: dict[str, str]) -> None:
        for key in filter(None, form.pop("delete", "").split(",")):
            config.pop(key, None)
        config.update(form)

    def _snapshot(self, method: str, name: str, form: dict[str, str]) -> tuple[int, Any]:
        if method == "GET":
            return 200, self.snapshots
        if method == "POST" and not name:
            self.snapshots.insert(0, {"name": form["snapname"], "snaptime": 5, "vmstate": 0})
            self.snapshots[-1]["parent"] = form["snapname"]
        elif method == "DELETE":
            self.snapshots = [r for r in self.snapshots if r["name"] != name]
        return 200, UPID

    def _vm(self, method: str, vmid: int, rest: str, form: dict[str, str]) -> tuple[int, Any]:
        if rest == "/config" and method == "GET":
            return 200, self.vms[vmid]
        if rest == "/config":
            if form.pop("digest", "d1") != self.vms[vmid]["digest"]:
                return 500, None
            self._configure(self.vms[vmid], form)
            return 200, None
        if rest.startswith("/agent/"):
            return self._agent(rest.removeprefix("/agent/"), form)
        if rest == "/migrate" and method == "GET":
            return 200, self.preconditions
        if rest == "/pending":
            return 200, [{"key": "memory", "value": 1, "pending": 2}, {"key": "cores", "value": 1}]
        if rest == "/unlink":
            self._configure(self.vms[vmid], {"delete": form["idlist"]})
            return 200, None
        if rest.startswith("/snapshot"):
            return self._snapshot(method, rest.removeprefix("/snapshot").strip("/"), form)
        if rest == "" and method == "DELETE":
            del self.vms[vmid]
        elif rest == "/template":
            self.vms[vmid]["template"] = 1
        elif rest == "/status/start":
            self.status[vmid] = "running"
        elif rest == "/status/stop":
            self.status[vmid] = "stopped"
        elif rest == "/vncproxy":
            return 200, {"port": "5900", "ticket": "PVEVNC:x/+", "password": "once"}
        return 200, UPID

    def _agent(self, command: str, form: dict[str, Any]) -> tuple[int, Any]:
        if self.guest_files is None:
            return 572, None
        # The real one hangs the agent of the guest until it restarts.
        assert str(form).isascii(), form
        if command == "file-write":
            self.guest_files[form["file"]] = form["content"].encode()
        elif command == "file-read":
            data = self.guest_files.get(form["file"])
            if data is None:
                return 573, None
            at, count = int(form["offset"]), int(form["count"])
            # As the real one: each MiB encoded on its own.
            parts = range(at, min(at + count, len(data)), 2**20)
            block = "".join(
                base64.b64encode(data[i : min(i + 2**20, at + count)]).decode() for i in parts
            )
            return 200, {"content": block, "truncated": int(at + count < len(data))}
        elif command == "exec":
            script, *given = form["command"][2:]
            if script.startswith("s=$1; shift"):
                script, *rest = given[1:]
                given = [given[0], *(base64.b64decode(a).decode() for a in rest)]
            if script.startswith("ln -s"):
                self.guest_files[given[2]] = self.guest_files[given[1]]
                return 200, {"pid": 7}
            if script.startswith("rm -f"):
                self.guest_files.pop(given[1], None)
                return 200, {"pid": 7}
            if script.startswith(": >"):
                self.guest_files[given[1]] = b""
                return 200, {"pid": 7}
            if script.startswith("for f"):
                self.said = "0\n" * (len(given) - 1)
                return 200, {"pid": 9}
            if script == "exit 0":
                return 200, {"pid": 7}
            if script.startswith("[ -f"):
                self.said = f"{len(self.guest_files.get(given[1], b''))}\n"
                return 200, {"pid": 9 if given[1] in self.guest_files else 8}
            if "head -c" in script:
                data = self.guest_files[given[1]][: int(given[2])]
                self.said = hashlib.sha256(data).hexdigest() + "  -\n"
                return 200, {"pid": 9}
            if "known" in script:
                part, path, digest = given[1:]
                data = self.guest_files.pop(part)
                assert hashlib.sha256(data).hexdigest() == digest
                self.guest_files[path] = data
                return 200, {"pid": 7}
            if script.startswith("[ -e"):
                return 200, {"pid": 7 if given[1] in self.guest_files else 8}
            if script.startswith("sha256sum"):
                self.said = hashlib.sha256(self.guest_files[given[1]]).hexdigest() + "  -\n"
                return 200, {"pid": 9}
            path, place = given[-2:]
            data, at = self.guest_files[path], int(place) * 49152
            piece = base64.b64decode(form["input-data"])
            with self.lock:
                data = self.guest_files[path].ljust(at, b"\0")
                self.guest_files[path] = data[:at] + piece + data[at + len(piece) :]
            return 200, {"pid": 7}
        pid = int(form.get("pid", 7))
        said = {"out-data": self.said} if pid == 9 else {}
        return 200, {"exited": 1, "exitcode": int(pid == 8), **said}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def _run(self) -> None:
                url = urlsplit(self.path)
                path = url.path.removeprefix("/api2/json")
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                query = url.query
                kind = self.headers.get("Content-Type", "")
                status, data = 200, None
                if kind.startswith("multipart/"):
                    head = f"Content-Type: {kind}\r\n\r\n".encode()
                    parts = BytesParser().parsebytes(head + raw).get_payload()
                    name = parts[-1].get_filename()  # type: ignore[union-attr,index]
                    body = parts[-1].get_payload(decode=True)  # type: ignore[union-attr,index]
                    content = parts[0].get_payload()  # type: ignore[union-attr,index]
                    fields = {
                        str(p.get_param("name", header="content-disposition")): str(p.get_payload())  # type: ignore[union-attr]
                        for p in parts[:-1]  # type: ignore[index]
                    }
                    assert list(fields) == ["content", "checksum-algorithm", "checksum"]
                    made = hashlib.new(fields["checksum-algorithm"], bytes(body)).hexdigest()
                    assert fields["checksum"] == made
                    fake.uploads[f"local:{content}/{name}"] = body  # type: ignore[assignment]
                    form = {"filename": str(name)}
                    data = UPID
                else:
                    form = {
                        k: v if k == "command" and len(v) > 1 else v[0]  # type: ignore[misc]
                        for k, v in parse_qs(query or raw.decode(), keep_blank_values=True).items()
                    }
                fake.requests.append((self.command, path, form))
                signed = self.headers.get("Cookie") == (
                    f"PVEAuthCookie=PVE%3Aroot%40pam%3A{fake.age}%2F%2B%3D"
                )
                wrote = self.command != "GET"
                if path != "/access/ticket" and not (
                    signed and (not wrote or self.headers.get("CSRFPreventionToken") == "csrf")
                ):
                    status = 401
                elif data is None:
                    status, data = fake.answer(self.command, path, form)
                answer = json.dumps(
                    {"data": data, "changes": fake.changes, "total": len(fake.log)}
                ).encode()
                self.send_response(status, REASONS.get(status))
                if "/journal" in path:  # compressed, asked or not
                    answer = gzip.compress(answer)
                    self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            do_GET = do_POST = do_PUT = do_DELETE = _run

        return Handler
