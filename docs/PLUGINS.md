# Plugins

A plugin adds one or more of these to KVM Studio:

- a **kind of server**: another hypervisor in File > Connect to Server, whose
  virtual machines are listed, started and stopped with the others;
- **checks** in Help > Diagnostics;
- **actions** in the menu of the virtual machines of this computer, and in those
  of any server (Proxmox VE, ESXi, or a plugin) and of its virtual machines;
- **windows** that show pages of its own: any HTML, CSS and JavaScript, opened
  from a menu or a button.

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
underscores), with at least two files:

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
api = 3
```

`api` is the version of [`kvmstudio.plugin_api`](../backend/kvmstudio/plugin_api.py)
the plugin was written for. Plugins written for versions 1 and 2 still work: version 2
added the actions on servers, and version 3 the windows. Only what is in that module is promised to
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
| `add_window(name, page, answer, ...)` | A window that shows `page`, an HTML file of the plugin. Needs `api = 3`. |
| `data_folder()` | The folder where the plugin keeps its own files, apart from its code: a plugin whose files change is turned off. Needs `api = 3`. |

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

### What a virtual machine is made of

`vm.details()` asks for the hardware of a virtual machine and for what its guest
says of itself. It works on those of this computer, of Proxmox VE and of ESXi,
changes nothing, and asks again at each call. Needs `api = 4`.

```python
def summary(vm):
    found = vm.details()
    if found.interfaces is None:
        return "Unknown: the guest agent does not answer"
    lines = [f"{i.name} {a.ip} {a.mask}" for i in found.interfaces for a in i.addresses]
    return "\n".join(lines) or "No address"
```

**`None` means unknown, an empty tuple means none.** A machine that is off, or
whose agent does not answer, has `None` where a running one without a DNS server
has `()`.

| Field | What it holds | Known without the agent |
| --- | --- | --- |
| `cards` | Network cards given to the machine: `mac`, `network`, `model`, `connected`. | Yes |
| `drives` | Disks and CD drives given to it: `name`, `device`, `bus`, `volume`. | Yes |
| `agent` | Whether the guest agent, or the tools of an ESXi guest, answered. | Yes |
| `system` | `id`, `name`, `version`, `kernel`, `host_name`. | No |
| `interfaces` | Interfaces as the guest sees them: `name`, `mac`, and `addresses` with `ip`, `prefix` and `mask`. Loopback is left out. | No |
| `gateways` | Default gateways, the preferred one first. | No |
| `dns` | DNS servers. | No |
| `disks` | File systems: `mount`, `device`, `file_system`, `size` and `used` in bytes. | No |

What can stay unknown while the agent answers:

- Some systems, Red Hat and those made from it among them, forbid the agent to
  read files: `gateways` and `dns` are then `None`. So they are on systems
  other than Linux and Windows.
- ESXi does not tell how the guest names its interfaces, nor its version and kernel.
- Through a Datacenter Manager, the guest cannot be asked.

A guest writes these answers itself: do not trust them more than the guest.

### Windows

What a window shows is up to the plugin: a form, a table, a chart, a canvas, a
whole application, with the scripts, styles, pictures and fonts that lie beside
the page.

```
my_plugin/
├── plugin.toml
├── plugin.py
└── web/
    ├── usage.html
    ├── usage.js
    └── usage.css
```

`plugin.py`:

```python
def usage(asked, place):
    code, output = place.vm.run(["df", "--output=target,pcent"])
    return {"code": code, "lines": output.splitlines()[1:]}


def register(api):
    api.add_window("Disk Usage", "web/usage.html", usage, on="vm", states=("running",))
```

`web/usage.html`:

```html
<!doctype html>
<meta charset="utf-8" />
<link rel="stylesheet" href="usage.css" />
<script src="kvmstudio.js"></script>
<script type="module" src="usage.js"></script>
<pre></pre>
```

`web/usage.js`:

```js
const { vm } = await kvmstudio.ready;
kvmstudio.setTitle(`Disks of ${vm.name}`);
const { lines } = await kvmstudio.call({ do: "read" });
document.querySelector("pre").textContent = lines.join("\n");
```

Where a window opens from:

| Option | What it takes |
| --- | --- |
| `on` | `"app"` (the default): the Tools menu. `"vm"`: the Plugins menu of the virtual machines of this computer. `"server"` and `"server_vm"`: the menu of servers, and of their virtual machines. |
| `menu` | With `"app"`: the name of a menu of its own in the menu bar, in place of Tools. Windows that give the same name share it. |
| `button` | `True`: also a button, in the toolbar with `"app"`, or on the page of the server or of its virtual machine. |
| `width`, `height` | The size of the page when it opens, 720 x 480 if left out. The person can resize the window: let the page follow it. |
| `kinds`, `servers`, `states` | As for the actions. |

`kvmstudio.js` is served beside every page, there is no file to add. It gives:

| Call | What it does |
| --- | --- |
| `await kvmstudio.ready` | `{ theme, language, vm, server }`: `"light"` or `"dark"`, `"en"` or `"fr"`, and what the window was opened on, or `null`. |
| `await kvmstudio.call(data)` | Calls `answer(data, place)` in `plugin.py` and gives what it returns: anything JSON can hold. What it raises comes as an error to catch. |
| `kvmstudio.setTitle(text)` | Changes the title of the window. |
| `kvmstudio.close()` | Closes it. The Escape key does too. |

In `answer`, `place.vm` and `place.server` are the same objects as the actions
get: `place.vm.run(...)`, `place.server.request(...)`.

To look like the rest of KVM Studio, the page can use its colours, which follow
the theme: `var(--surface)`, `var(--text)`, `var(--text-muted)`, `var(--border)`,
`var(--border-strong)`, `var(--accent)`, `var(--accent-text)`, `var(--radius)`,
`var(--font-ui)` and `var(--font-size)`. `<html data-theme="dark">` tells the
theme to the style sheets.

A page is kept apart from the interface of KVM Studio: it does not reach it, nor
its API, other than through `kvmstudio.call`. So it has no `localStorage` and no
cookies: keep things in `data_folder()`, through `answer`. It may load things
from the Internet over HTTPS; what it needs to work is better put in the plugin.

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

## Examples

[`examples/plugins/notebook`](../examples/plugins/notebook) keeps notes about
each virtual machine. It is the one to start from for windows: a menu and a
button of its own, a window for each virtual machine, and a file it keeps.

[`examples/plugins/libvirt_ssh`](../examples/plugins/libvirt_ssh) manages the
virtual machines of another Linux computer that runs libvirt, over SSH, with
nothing to install there. It also adds an action to its servers, with a button,
and one to their virtual machines. It was tried with a Debian 13 host.
