# Backends

KVM Studio reaches the hypervisor through a backend. There are two: Linux
(`kvmstudio.backend.linux`), QEMU/KVM driven through libvirt, and Windows
(`kvmstudio.backend.windows`), QEMU processes driven directly. This page describes the contract a backend keeps, for whoever writes or changes
one. The layers and their dependency rules are in
[ARCHITECTURE.md](ARCHITECTURE.md#backends).

## The contract

The contract is `kvmstudio/backend/protocol.py`. A backend is an object with
read-only facets, each grouping the operations of one area:

| Facet | Operations |
| --- | --- |
| `host` | `info`, `hardware`, `kvm`, `memory_used_by_vms` |
| `vms` | `summaries`, `files`, `records`, `record`, `set_metadata`, `rebase_files`, `repoint_disks`, `adopt_copies`, `undefine`, `snapshot_count`, `firmware_variables`, `set_firmware_variables`, `set_template`, `linked_clones`, `first_start`, `press_enter`, `ended_by_itself`, `power`, `rename`, `running`, `stop_running` |
| `storage` | `format_from_name`, `backing_files`, `image_info`, `rebase_unsafe`, `convert`, `copy_with_progress`, `copy_from_socket` |
| `creation` | `create`, `prepare_clone`, `prepare_export` |
| `hardware` | `get`, `set_cpu_memory`, `set_notes`, `add_nic`, `update_nic`, `new_mac`, `remove_nic`, `add_cdrom`, `remove_cdrom`, `set_media` |
| `disks` | `size`, `expand`, `default_dir`, `add`, `remove` |
| `options` | `get`, `update`, `after_reboot` |
| `usb` | `devices`, `connect`, `disconnect` |
| `pci` | `groups`, `of_vm`, `add`, `remove` |
| `folders` | `all`, `add`, `remove` |
| `snapshots` | `all`, `limits`, `check_new`, `take`, `revert`, `delete` |
| `networks` | `all`, `bridges`, `free_number`, `free_subnet`, `create`, `plan_update`, `update`, `rename`, `set_state`, `delete`, `restore_defaults`, `port_forwards`, `set_port_forwards`, `leases` |
| `isos` | `access`, `fix_access`, `cdroms`, `declared_libraries`, `declare_library`, `withdraw_library` |
| `scan` | `found`, `plan`, `import_found` |
| `console` | `open_vnc`, `open_serial` |
| `display` | `info`, `enable_console` |
| `guest_tools` | `state`, `insert`, `eject`, `agent_responds` |
| `events` | `subscribe`, `unsubscribe`, `ping` |
| `setup` | `account`, `host_checks`, `account_access`, `grant_account_access`, `default_networks`, `create_default_networks` |
| `uninstall` | `plan`, `execute`, `installed_from_package`, `package_present`, `remove_package` |
| `platform` | `usage`, `host_addresses`, `listening_ports`, `open_lan_port`, `close_lan_port`, `environment_checks`, `uninstall_in_terminal`, `network_state`, `ping`, `work_when_closed` |

Each operation is documented where it is declared. The rules every backend
follows:

- **Plain values.** Operations take and return the types of
  `kvmstudio/backend/types.py`. The files of a VM (`VmFiles`: its disks, its
  UEFI variables file, KVM Studio's own fields) are what the library reasons
  on; its record (`VmRecord`) adds its state and its notes, for the list.
  `vms.files` must stay cheaper than `vms.records`: the library asks for it
  on every change. Nothing of the hypervisor (a document, a connection, a
  handle) is handed to the core.
- **KVM Studio's fields.** A backend keeps the fields the core gives it with
  `vms.set_metadata` (folder, library, profile...) with the VM, and returns
  them in its record. The Linux backend writes them in the domain
  `<metadata>`.
- **Typed errors.** A backend fails with the errors of
  `kvmstudio/backend/errors.py`. A missing VM is `NotFound`, a VM in the wrong
  state or a name already taken is `Conflict`, a refused request is `Invalid`
  or `Denied`, something this backend cannot do at all is `Unsupported`, a
  component that does not answer is `Unavailable`. The code of the error is
  the one the interface translates: keep the existing codes for the same
  failures. Errors of the hypervisor's own library are translated before they
  leave the backend; `register_native` lets the core read the ones that may
  still pass.
- **Capabilities.** `capabilities` (`kvmstudio/backend/capabilities.py`)
  declares what the backend handles. A feature it does not handle is hidden;
  its operations raise `Unsupported`.
- **Events.** `events.subscribe` reports `VmEvent`s (a VM changed, was
  removed, rebooted itself) and the loss of the link to the hypervisor, from
  any thread. `events.ping` fails while the hypervisor is away.
- **The core's rules.** The rules of `kvmstudio/rules.py` (ISO images from
  the libraries only, disks and backing chains inside the library for a LAN
  guest, never another VM's disk) are applied by the backend where it opens a
  file, with the `confined` flag the core passes. A backend never adds rules
  of its own and never skips these.

## Writing a backend

1. Create a package next to `kvmstudio/backend/linux`, with one class per
   facet and a backend class holding them and its `Capabilities`.
2. Implement every operation of `protocol.py`. Raise `Unsupported` for what
   the platform cannot do, and declare it in the capabilities.
3. Have `kvmstudio/backend/select.py` open it, from the configuration. The
   core never names a backend.
4. Keep the dependency rules: the core does not import the new package, and
   the architecture test (`tests/backend/test_architecture.py`) says so.

mypy checks that a class implements the whole protocol when it is used as a
`Backend`; the in-memory backend of the tests does it in `_conforms()`.

## Validating a backend

`tests/contract/test_contract.py` holds the checks every backend must
pass: VMs created and listed, a missing VM `NotFound`, a name taken and a
repeated power action a `Conflict`, renames, KVM Studio's fields kept,
hardware changes, snapshots, networks, a VM forgotten, events reported.
They run on:

- `fake`: the in-memory backend of the tests, `tests/backend/fake_backend.py`;
- `libvirt-test`: the Linux backend on a private libvirt test driver;
- `libvirt`: the Linux backend on a real libvirt, when
  `KVMSTUDIO_CONTRACT_URI` names one;
- `windows`: the Windows backend with real QEMU processes, on Linux too, when
  QEMU is installed. The CI runs it on Windows as well.

A new backend gets an entry in `BACKENDS` in that file. To check the Linux
backend on a real hypervisor without touching the system's VMs:

```bash
KVMSTUDIO_CONTRACT_URI=qemu:///session .venv/bin/pytest tests/contract --basetemp=/tmp/q
```

What the tests create there is named `test-contract-...` and removed at the
end. A short `--basetemp` keeps the session daemon's socket paths under the
Unix limit.

The characterization tests (`tests/backend/characterization`) freeze what the
Linux backend does: the HTTP answers of a complete scenario, every change it
sends to libvirt with the exact XML, and every command run on the host. A
change to the Linux backend that is not meant to change its behaviour leaves
them untouched; one that is meant to writes the references again with
`KVMSTUDIO_WRITE_REFERENCES=1`, and the difference is reviewed.
