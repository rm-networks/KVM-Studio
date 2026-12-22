import { createContext, useContext } from "react";

import type { PvePower, PveServer, PveVm } from "../../api/client";

/** A VM of a Proxmox VE server, with the server it is on. */
export interface RemoteVm {
  server: PveServer;
  vm: PveVm;
}

export interface PveActions {
  servers: PveServer[];
  /** VMs of the connected servers, by server id; absent until first read. */
  vms: ReadonlyMap<string, PveVm[]>;
  /** Asks who signs in, on a new server or on a known one. */
  connect: (server?: PveServer) => void;
  disconnect: (server: PveServer) => void;
  forget: (server: PveServer) => void;
  create: (server: PveServer) => void;
  openTab: (remote: RemoteVm) => void;
  power: (remote: RemoteVm, action: PvePower) => void;
  settings: (remote: RemoteVm) => void;
  clone: (remote: RemoteVm) => void;
  toTemplate: (remote: RemoteVm) => void;
  remove: (remote: RemoteVm) => void;
  download: (remote: RemoteVm) => void;
  refresh: () => void;
}

/** Null for a guest of LAN sharing: servers belong to the owner. */
export const PveContext = createContext<PveActions | null>(null);

export const usePve = () => useContext(PveContext);

/** The tab of a remote VM: "pve:<server>:<vmid>", never a UUID. */
export const remoteTab = (server: string, vmid: number) => `pve:${server}:${vmid}`;

export const isRemoteTab = (id: string) => id.startsWith("pve:");

export function findRemote(pve: PveActions | null, tab: string): RemoteVm | null {
  if (!pve || !isRemoteTab(tab)) return null;
  const [, serverId, vmid] = tab.split(":");
  const server = pve.servers.find((s) => s.id === serverId);
  const vm = server && pve.vms.get(server.id)?.find((v) => v.vmid === Number(vmid));
  return server && vm ? { server, vm } : null;
}

/** The address of the web interface of a server. */
export function webAddress(server: PveServer, vmid?: number): string {
  const host = server.host.includes(":") ? `[${server.host}]` : server.host;
  const at = vmid === undefined ? "" : `/#v1:0:=qemu%2F${vmid}`;
  return `https://${host}:${server.port}${at}`;
}
