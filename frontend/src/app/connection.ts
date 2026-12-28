import { APP_NAME } from "../brand";
import { isEsxiId, isPeerId, isPluginId, peerScope } from "../api/client";
import { shownName } from "../features/pve/address";
import { isRemoteTab, type PveActions, serverTab } from "../features/pve/pveContext";
import type { PeersActions } from "../features/peers/peersContext";

/** The server or the other KVM Studio a tab is about. */
export interface Connection {
  name: string;
  /** Who is signed in, and where when the name does not say it: "root@pam, 192.0.2.10". */
  account: string;
  /** What it runs, when known. */
  product: string;
  state: "connected" | "away" | "off";
  /** Its VMs, null until they are read. */
  vms: { state: string }[] | null;
}

const signedIn = (user: string, host: string, name: string) =>
  name === host ? user : `${user}, ${host}`;

/** Null for what is on this computer. */
export function connectionOf(
  tab: string,
  pve: PveActions | null,
  peers: PeersActions | null,
): Connection | null {
  const state = (connected: boolean, away: boolean) =>
    !connected ? "off" : away ? "away" : "connected";
  if (pve && isRemoteTab(tab)) {
    const server = pve.servers.find(
      ({ id }) => tab === serverTab(id) || tab.startsWith(`${serverTab(id)}:`),
    );
    if (!server) return null;
    return {
      name: shownName(server),
      account: signedIn(server.username, server.host, shownName(server)),
      product: isPluginId(server.id)
        ? ""
        : server.manager === "pdm"
          ? "Datacenter Manager"
          : server.manager
            ? "vCenter"
            : isEsxiId(server.id)
              ? "ESXi"
              : "Proxmox VE",
      state: state(server.connected, pve.away.has(server.id)),
      vms: pve.vms.get(server.id)?.filter((vm) => !vm.template) ?? null,
    };
  }
  if (peers && isPeerId(tab)) {
    const peer = peers.peers.find(({ id }) => tab.startsWith(peerScope(id)));
    if (!peer) return null;
    return {
      name: shownName(peer),
      account: signedIn(peer.user, peer.host, shownName(peer)),
      product: APP_NAME,
      state: state(peer.connected, peers.away.has(peer.id)),
      vms: peers.vms.get(peer.id) ?? null,
    };
  }
  return null;
}
