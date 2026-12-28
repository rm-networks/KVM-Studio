"""The VMs of another KVM host, through libvirt over SSH.

An example of a server type: File > Connect to Server gets a new choice. Its
servers and their VMs also get an entry of their own in their menus. It
signs in with the SSH key or agent of the account, and that host must already
be known to ssh: connect to it once from a terminal.
"""

from __future__ import annotations

from urllib.parse import quote, urlencode

import libvirt

from kvmstudio.plugin_api import Login, PluginApi, PluginError, Server, Vm

STATES = {
    libvirt.VIR_DOMAIN_RUNNING: "running",
    libvirt.VIR_DOMAIN_BLOCKED: "running",
    libvirt.VIR_DOMAIN_PAUSED: "paused",
    libvirt.VIR_DOMAIN_SHUTDOWN: "running",
    libvirt.VIR_DOMAIN_SHUTOFF: "shutoff",
    libvirt.VIR_DOMAIN_CRASHED: "shutoff",
}


class Session:
    def __init__(self, login: Login) -> None:
        host = f"[{login.host}]" if ":" in login.host else login.host
        # no_tty: a password that ssh would ask for in a terminal is an error.
        options = urlencode({"no_tty": 1})
        self._uri = f"qemu+ssh://{quote(login.username)}@{host}:{login.port}/system?{options}"
        self._connection = self._open()

    def _open(self) -> libvirt.virConnect:
        try:
            return libvirt.open(self._uri)
        except libvirt.libvirtError as exc:
            raise PluginError(str(exc)) from exc

    def _alive(self) -> libvirt.virConnect:
        if not self._connection.isAlive():
            self._connection = self._open()
        return self._connection

    def vms(self) -> list[Vm]:
        found = []
        try:
            for domain in self._alive().listAllDomains():
                state, _max_kib, kib, vcpus, _time = domain.info()
                found.append(
                    Vm(
                        id=domain.UUIDString(),
                        name=domain.name(),
                        state=STATES.get(state, "unknown"),
                        vcpus=vcpus,
                        memory_mib=kib // 1024,
                        node=self._connection.getHostname(),
                    )
                )
        except libvirt.libvirtError as exc:
            raise PluginError(str(exc)) from exc
        return found

    def power(self, vm: str, action: str) -> None:
        try:
            domain = self._alive().lookupByUUIDString(vm)
            {
                "start": domain.create,
                "shutdown": domain.shutdown,
                "reboot": domain.reboot,
                "poweroff": domain.destroy,
                "reset": domain.reset,
                "pause": domain.suspend,
                "resume": domain.resume,
            }[action]()
        except libvirt.libvirtError as exc:
            raise PluginError(str(exc)) from exc

    def summary(self) -> str:
        try:
            host = self._alive()
            _arch, mib, cpus, *_rest = host.getInfo()
            return f"{host.getHostname()}: {cpus} CPUs, {mib // 1024} GiB, {host.getType()}"
        except libvirt.libvirtError as exc:
            raise PluginError(str(exc)) from exc

    def start_with_host(self, vm: str) -> bool:
        """The other way round from now on."""
        try:
            domain = self._alive().lookupByUUIDString(vm)
            wanted = not domain.autostart()
            domain.setAutostart(wanted)
        except libvirt.libvirtError as exc:
            raise PluginError(str(exc)) from exc
        return wanted


def _summary(server: Server) -> str:
    return server.session.summary()


def _start_with_host(server: Server, vm: Vm) -> str:
    starts = server.session.start_with_host(vm.id)
    return f"{vm.name} {'starts' if starts else 'no longer starts'} with {server.name}"


def register(api: PluginApi) -> None:
    api.set_server_type(
        "KVM host over SSH",
        22,
        Session,
        actions=("start", "shutdown", "reboot", "poweroff", "reset", "pause", "resume"),
        tls=False,
        password=False,
    )
    # Only on the servers of this plugin: they are the ones with its session.
    api.add_server_action("About This Host", _summary, kinds=("plugin",), button=True)
    api.add_server_vm_action(
        "Start With the Host, or No Longer", _start_with_host, kinds=("plugin",)
    )
