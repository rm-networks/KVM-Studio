# Virtual networks

This page is about Linux. The networks of the Windows version are described in
[WINDOWS.md](WINDOWS.md#networks).

The virtual network editor (Edit > Virtual Network Editor) shows every libvirt
network of the machine, including those created with virt-manager.

## Types

| Type | What libvirt does | Access |
| --- | --- | --- |
| Host-only | network without `<forward>` | between VMs, and with the host when the host card is connected |
| Host-only without host card | no address on the bridge | isolated lab segment (LAN-1, DMZ...) |
| NAT | `<forward mode='nat'/>` | outside access through the host address |
| Routed | `<forward mode='route'/>` | outside, with the addresses of the VMs: the router of the local network needs a route back to them |
| Bridged | `<forward mode='bridge'>` on a wired card of the computer | the local network itself, like a computer plugged into it |

The libvirt DHCP service needs an address on the bridge: ticking DHCP implies
the host virtual card. A NAT network always has this address.

Networks of another type (bridge, open...) are shown, started, stopped,
renamed and deleted here, but their settings are changed in virt-manager.

## Names

KVM Studio names its bridges `kvmnetN` (1 to 99). `kvmnet0` is the
name given to the first bridged network, which has no bridge of its own. The
libvirt network name can differ from the bridge (for example `LAN-1` on bridge
`kvmnet4`). Renaming a network updates the VMs using it; it is refused while a
running VM is connected to it.

Default networks, created at first run or by "Restore Defaults":

- `kvmnet0`: Bridged, on the wired card in use (the one with the default route
  first). Where a bridged network exists already, none is added, and "Restore
  Defaults" leaves it on its card;
- `kvmnet1`: Host-only with DHCP;
- `kvmnet8`: NAT with DHCP.

The subnets of the last two are chosen so as not to overlap the local network or the other
libvirt networks (192.168.101.0/24 and 192.168.108.0/24 when free).

## Bridged

"Add Bridged…" asks for a wired card of the computer. Its VMs get their
addresses from the local network, and other computers reach them directly.

- libvirt gives each VM card a macvtap interface on the chosen card. The card
  of the computer keeps its address and its settings: nothing is changed in
  NetworkManager. The interfaces are named `ks-*`, so the network menu of the
  desktop hides them; `ip link` shows them.
- A VM and this computer do not reach each other through a bridged network:
  that is how macvtap works. Add a second card on a host-only network when they
  must.
- The network of the computer is never cut, neither when a bridged network is
  made nor when it is removed: no bridge is built, and the card is not touched.
- **On Wi-Fi**, no bridged network is made, and the first-run assistant and the
  editor say why. An access point only answers the card that signed in to it: the
  VMs would get no address. Use the NAT network, with port forwarding for what other
  computers must reach, or plug in a cable or a USB network adapter and use Add
  Bridged.
- A switch that accepts one address per port refuses the VMs too.
- A running VM moves to or from a bridged network at its next start.

On Windows, the same button needs Npcap: see
[WINDOWS.md](WINDOWS.md#bridged-networks).

## Addresses and DHCP

- **Host address.** The host's own address can be anywhere in the subnet (for
  instance `.254` instead of `.1`), neither the network nor the broadcast
  address. When it falls inside the DHCP range, the range is moved off it. With
  libvirt, this address is also the gateway and the DNS server of the VMs on a
  NAT network.
- **Gateway announced by DHCP** (DHCP Settings, host-only networks). libvirt
  announces none on a host-only network; the editor can announce the host
  address or another one, for instance a firewall VM that routes the segment.
  It is written as a libvirt dnsmasq option
  (`<dnsmasq:option value='dhcp-option=option:router,X'/>`), which virt-manager
  and virsh keep. A NAT network always announces the host address.
- **Reservations** (Reservations, networks with DHCP): the same address for a card,
  given or taken back without restarting the network. The VM gets it at its next
  request. They are the `<host mac=... ip=.../>` of libvirt: those set with `virsh
  net-update` show too.

## VLANs

With libvirt 11.0 or later, a NAT, host-only or routed network can carry 802.1Q VLANs:
tick **VLANs** in its settings, then give each card its own in the designer or in the
settings of the VM.

- `10`: the VM is in VLAN 10 and knows nothing of it.
- `10, 20`: the card carries both, tagged. That is the card of a router or a firewall, which
  makes one interface for each inside its system.
- Nothing: the card talks to the cards without a VLAN, and to this computer.

This computer has no VLAN: its address, its DHCP server and its NAT serve the cards without
one. Inside a VLAN, a VM of yours gives the addresses and the way out. The lab
[Router between VLANs](../labs/README.md) shows it.

libvirt then keeps the table of the addresses of the bridge itself. A card that sends with
other addresses than its own is cut off on such a network: a nested hypervisor with its own
bridged VMs, or a CARP address with a virtual MAC. Leave VLANs off for them.

## Network Lab Designer

Tools > Network Lab Designer draws the networks and the VMs of a folder, or all of them.

It opens in a tab, next to those of the VMs, and stays there while you use them.

- Drag a type of network onto the drawing to create it. Drag from the port of a VM to a
  network to give it a network adapter there.
- Each cable goes from a port of the VM to a port of the network. Click a box or a cable:
  its settings are on the right. A dashed cable is unplugged.
- Under the drawing, what does not hold together: subnets that overlap, two machines with
  the same address, a reservation outside the subnet, a VLAN with a single card, a network
  that is off, a VM without a card. The networks without DHCP share one line.
- Start Lab and Shut Down Lab take the VMs of the folder in their
  [start order](GUIDES.md#a-lab-that-starts-in-order), and start the networks first.
- Export writes the networks, the description of the VMs, the VLANs, the reservations and
  the start order to one file, without the disks. Import reads it, says what is there
  already, asks for the installation images, and builds the rest. If something fails, what
  was made is removed.

The places of the boxes are kept on this computer only.

## Changes

What libvirt 12 changes on a running network (`net-update`): the DHCP range. The type, the subnet, the host address and the announced
gateway need the network to restart, and libvirt does not plug the cards of
running VMs back into the bridge afterwards. When running VMs use the network,
the editor lists them and asks first: they are shut down (powered off after
60 s if confirmed again), the network restarts, then they start again.

## NAT port forwarding

NAT Settings > Port Forwarding, as in Workstation: Host port, Type (TCP or
UDP), VM IP address, VM port and Description, with Add, Remove and Properties.
The administrator writes every field; KVM Studio neither looks the VM address
up nor fixes it. The host address is 127.0.0.1 by default and can be any
address, 0.0.0.0 included. A host port something already listens on is only
mentioned.

The rules are a root operation of the helper (`set_port_forwards`,
administrator password every time). It checks the protocol (tcp or udp), the
ports (1 to 65535), the host address, and that the VM address lies in the
subnet of the libvirt network, which it reads from libvirt itself. It keeps the
rules in `/var/lib/kvm-studio/port-forwards.json` and writes the whole nftables
table `inet kvmstudio` again at each change; no other table, firewalld
included, is touched. When libvirt creates a `kvmnet` bridge (a network
starts), a udev rule (`/usr/lib/udev/rules.d/90-kvm-studio.rules`) starts
`kvmstudio-bridge@<bridge>.service`, which writes it again and sets
`route_localnet` on the new bridge. There is no libvirt hook: on Fedora,
SELinux keeps `virtnetworkd` from running one, and a hook it cannot run makes
every VM start fail. `kvmstudio-forwards.service` writes the table again
after nftables or firewalld restart or reload (`systemctl restart nftables`
flushes every table). Deleting a network deletes its rules, and removing the
package deletes the table.

- From the host itself (127.0.0.1 or another of its addresses), connections go
  through the `output` chain. For 127.0.0.1, the network bridge gets
  `route_localnet`, and a rule drops anything a VM sends to 127.0.0.0/8 through
  it.
- From other machines (a host address other than 127.0.0.1, or 0.0.0.0), the
  `prerouting` chain forwards the connection, but libvirt 12's own rules
  (`ip libvirt_network`, chain `guest_input`) refuse new connections to a NAT
  network. KVM Studio does not change that table: opening a forwarded port to
  the LAN needs a rule of the administrator's.

## Diagnosis

Edit > Virtual Network Editor > Diagnose (owner only) reads the state of the computer and
of the virtual networks, and says what is wrong in plain words: cards without cable or
address, no gateway, a gateway that does not answer, names not found, a virtual network
stopped or that gave no address, two networks with the same addresses, traffic blocked by
another program. Type an address, and a port if you like, to try it.

Everything is only read: `ping`, a name lookup and one connection. Nothing is changed.
A gateway may refuse ping and work well; the result says so.

## Hidden from the network applet

The package installs `/etc/NetworkManager/conf.d/90-kvm-studio.conf`, which
keeps the `kvmnet*` bridges, the `ks-*` VM cards and the `vnet*` cards libvirt
names itself (VMs created elsewhere) out of the desktop network applet.
`virbr*` and every other interface are left alone. It declares a `[device-kvm-studio]` section (`managed=0`) rather than
the `[keyfile] unmanaged-devices` key: another `conf.d` file setting that key
(for `virbr*`, for instance) would replace it, while `[device-*]` sections add
up. At installation, the package also releases the bridges and cards
NetworkManager had already taken ("connected (externally)") and deletes the
profiles left on these interfaces.

From the sources, it can be installed by hand:

```bash
sudo cp packaging/networkmanager/90-kvm-studio.conf /etc/NetworkManager/conf.d/
```

```bash
sudo systemctl reload NetworkManager
```

Check: the `kvmnet*`, `ks-*` and `vnet*` interfaces must show as "unmanaged".

```bash
nmcli device status
```

## Implementation and schedule

| Type | Implementation | Phase |
| --- | --- | --- |
| Host-only | network without `<forward>`; `<ip>` when the host card is connected; optional `<dhcp>` | MVP |
| NAT | `<forward mode='nat'/>` with DHCP | MVP |
| NAT port forwarding | nftables table `inet kvmstudio` managed by the helper; other tables are never changed | V1 |
| Bridged (wired) | `<forward mode='bridge'>` with macvtap | 1.1.9 |
| Bridged on Windows (wired) | frames carried by Npcap | 1.2.2 |
| Transparent Bridged for Wi-Fi (proxy ARP and DHCP relay) | to prototype | V2 |

VM cards are named `ks-<id>-<n>` (15 characters at most). The prefixes reserved
by libvirt (`vnet`, `macvtap`, `macvlan`) are never used.

With `qemu:///session`, the `kvmnet` networks are not available.

Docker sets the FORWARD chain to DROP, which cuts the outside access of NAT
networks. KVM Studio detects and reports it without changing the host
configuration.

Useful checks:

```bash
virsh -c qemu:///system net-list --all
```

```bash
ip -br link | grep -E 'kvmnet|ks-|vnet'
```

```bash
sudo nft list table inet kvmstudio
```
