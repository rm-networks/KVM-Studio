# Plugins

A plugin adds one or more of these to KVM Studio:

- a **kind of server**: another hypervisor in File > Connect to Server, whose
  virtual machines are listed, started and stopped with the others;
- **checks** in Help > Diagnostics;
- **actions** in the menu of the virtual machines of this computer, and in those
  of any server (Proxmox VE, ESXi, or a plugin) and of its virtual machines.

## Using one

Tools > Plugins lists the plugins of your folder: `~/.config/kvm-studio/plugins`
on Linux, the `plugins` folder beside `config.toml` on Windows. Add one from a
ZIP file, or put its folder there.

A plugin is a program that runs with all your rights. It can read your files,
your servers and your virtual machines, and KVM Studio does not check what it
does. That is why:

- none runs before you turned it on;
- one whose files changed since is off until you turn it on again;
- sharing accounts see neither the plugins nor their servers.

## Writing one

A folder whose name is the id of the plugin (lower case letters, digits and
underscores), with two files:

```
my_plugin/
├── plugin.toml
└── plugin.py
```

`plugin.toml`:

```toml
name = "My hypervisor"
version = "1.0"
description = "One or two sentences."
author = "You"
api = 2
```

`api` is the version of [`kvmstudio.plugin_api`](../backend/kvmstudio/plugin_api.py)
the plugin was written for. Plugins written for version 1 still work: version 2
only adds the actions on servers. Only what is in that module is promised to
stay: the rest of KVM Studio may change with any version.

`plugin.py` has a function `register(api)`:

```python
from kvmstudio.plugin_api import Login, PluginApi, PluginError, Problem, Vm


class Session:
    def __init__(self, login: Login) -> None:
        # Sign in here. Raise PluginError with a sentence when it fails.
        self.login = login

    def vms(self) -> list[Vm]:
        return [Vm(id="42", name="web", state="running", vcpus=2, memory_mib=2048)]

    def power(self, vm: str, action: str) -> None: ...


def register(api: PluginApi) -> None:
    api.set_server_type("My hypervisor", 443, Session, actions=("start", "shutdown"))
    api.add_check(lambda: [Problem("ok", "Everything answers")])
    api.add_vm_action("Say hello", lambda vm: f"Hello from {vm.name}")
```

| Call | What it does |
| --- | --- |
| `set_server_type(name, port, connect, ...)` | One kind of server for each plugin. `connect(login)` returns an object with `vms()` and `power(vm, action)`. Only the actions listed in `actions` are offered. |
| `add_check(check)` | `check()` returns a list of `Problem(status, text, hint)`. It looks, and changes nothing. |
| `add_vm_action(name, action)` | `action(vm)` returns the sentence to show. `vm.run(["/bin/sh", "-c", "..."])` runs a command in the guest, through its agent. |
| `add_server_action(name, action, ...)` | An entry in the menu of servers. `action(server)` returns the sentence to show, or nothing. Needs `api = 2`. |
| `add_server_vm_action(name, action, ...)` | The same for the virtual machines of servers: `action(server, vm)`. Needs `api = 2`. |

### Actions on servers

```python
def wake(server):
    send_magic_packet(MACS[server.host])
    return f"{server.name} was asked to wake up"


def register(api):
    api.add_server_action(
        "Wake Up",
        wake,
        kinds=("proxmox", "esxi"),
        servers=("pve.example.lan",),
        states=("disconnected", "unreachable"),
        confirm="Wake this server up?",
    )
    api.add_server_vm_action(
        "Current Configuration",
        lambda server, vm: str(server.request("GET", f"/nodes/{vm.node}/qemu/{vm.id}/config")),
        kinds=("proxmox",),
        states=("running",),
        button=True,
    )
```

These say where and when an action is offered. What is left out does not limit it:

| Option | What it takes |
| --- | --- |
| `kinds` | `"proxmox"`, `"esxi"` (vCenter servers too), `"plugin"` (the servers of any plugin). |
| `servers` | Addresses, or the names the person gave. |
| `states` | For a server: `"connected"` (the default alone), `"disconnected"`, `"unreachable"` (signed in, but it stopped answering). For a virtual machine: `"running"`, `"paused"`, `"shutoff"`, `"suspended"`. |
| `confirm` | A question asked before the action runs. |
| `button` | `True`: also a button on the page of the server, or of the virtual machine. |

An action runs in the background, as a task the person sees. It is given:

- `server`: its `id`, `name`, `host`, `port`, `username`, `kind` and `state`. The
  password is never there.
- `server.request(method, path, params)`, on a Proxmox VE server that is
  connected: any call of its API, with the rights of the account signed in.
- `server.session`, on a connected server of the type the same plugin brings:
  what its `connect` returned.
- `vm`: a `Vm`, as the ones `vms()` returns.

Good to know:

- `login.tls` is an `ssl.SSLContext` that only accepts the certificate the
  person agreed to. Give it to every connection you open. A server type that
  does not use TLS says `tls=False`, and one that signs in with a key says
  `password=False`.
- The password is given to `connect` and is not written anywhere. Do not write
  it either.
- `vms()` is asked every few seconds, and the methods run in threads: several
  may run at once.
- `Vm.id` must not change from one call to the next.
- Other files of the folder are imported with `from .other import something`.
- The libraries are those of the Python that runs KVM Studio. The Windows
  version comes with its own Python, which only has what KVM Studio itself uses.
- What a plugin raises is shown as the answer of the plugin, and the details
  are in the log (Help > Diagnostics).

To share a plugin, make a ZIP file of its folder.

## Example

[`examples/plugins/libvirt_ssh`](../examples/plugins/libvirt_ssh) manages the
virtual machines of another Linux computer that runs libvirt, over SSH, with
nothing to install there. It also adds an action to its servers, with a button,
and one to their virtual machines. It was tried with a Debian 13 host.
