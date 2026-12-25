import { createContext, useContext } from "react";

import { peerScope, type PeerInfo, type VmSummary } from "../../api/client";
import { type MenuEntry, item, sep } from "../../components/menuModel";

import type { Away } from "../pve/away";

/** The other KVM Studio, and their VMs: those have ids of their own (peerScope). */
export interface PeersActions {
  peers: PeerInfo[];
  /** VMs of the connected peers, by peer id; absent until first read. */
  vms: ReadonlyMap<string, VmSummary[]>;
  /** Peers that do not answer for now. */
  away: Away;
  connect: (peer: PeerInfo) => void;
  disconnect: (peer: PeerInfo) => void;
  /** Asks for the name it is shown with. */
  rename: (peer: PeerInfo) => void;
  forget: (peer: PeerInfo) => void;
  create: (peer: PeerInfo) => void;
  /** Asks where a VM of a peer goes on this computer. */
  download: (vm: VmSummary, folder?: string) => void;
  /** Asks where a VM of this computer goes on a peer. */
  upload: (vm: VmSummary, peer?: PeerInfo) => void;
  refresh: () => void;
  /** After a connection made in the dialog. */
  connected: (peer: PeerInfo) => void;
}

/** Null for a guest of LAN sharing. */
export const PeersContext = createContext<PeersActions | null>(null);

export const usePeersContext = () => useContext(PeersContext);

/** The other computer a tab shows, rather than one of its VMs. */
export const findPeer = (peers: PeersActions | null, tab: string): PeerInfo | null =>
  peers?.peers.find((p) => peerScope(p.id) === tab) ?? null;

export function peerMenu(
  peer: PeerInfo,
  peers: PeersActions,
  t: (key: string) => string,
): MenuEntry[] {
  return [
    ...(peer.connected
      ? [
          item(t("menu.newVm"), undefined, () => peers.create(peer)),
          sep,
          item(t("pve.disconnect"), undefined, () => peers.disconnect(peer)),
        ]
      : [item(t("pve.connect"), undefined, () => peers.connect(peer))]),
    item(t("menu.rename"), undefined, () => peers.rename(peer)),
    item(t("pve.forget"), undefined, () => peers.forget(peer)),
  ];
}
