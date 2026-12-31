import { createContext, useContext } from "react";

import {
  isEsxiId,
  isManagedId,
  isPluginId,
  type PvePower,
  type PveServer,
  type PveVm,
  type VmSummary,
} from "../../api/client";

import { features } from "../../platform/features";
import type { PluginOffer } from "../plugins/pluginStore";
import type { SnapshotKind } from "../snapshots/SnapshotRequest";
import type { Away } from "./away";

/** A VM of a server, with the server it is on. */
export interface RemoteVm {
  server: PveServer;
  vm: PveVm;
}

/** What is copied to a server: a VM of this computer, or of another server. */
export type CopySource = { local: VmSummary } | { remote: RemoteVm };

export interface PveActions {
  servers: PveServer[];
  /** VMs of the connected servers, by server id; absent until first read. */
  vms: ReadonlyMap<string, PveVm[]>;
  /** Servers that do not answer for now. */
  away: Away;
  /** Asks who signs in, on a new server or on a known one. */
  connect: (server?: PveServer) => void;
  /** The same on a server a manager told the address of. */
  connectTo: (host: string) => void;
  disconnect: (server: PveServer) => void;
  /** Asks for the name it is shown with. */
  rename: (server: PveServer) => void;
  forget: (server: PveServer) => void;
  create: (server: PveServer) => void;
  openTab: (remote: RemoteVm) => void;
  /** The page of the server itself, or of one of its hosts. */
  openServer: (server: PveServer, host?: string) => void;
  /** The host asked last, by server id: a new object each time. */
  asked: ReadonlyMap<string, { host: string }>;
  power: (remote: RemoteVm, action: PvePower) => void;
  settings: (remote: RemoteVm) => void;
  snapshots: (remote: RemoteVm, kind?: SnapshotKind) => void;
  /** Copies files with a VM; those given are ready to be sent. */
  files: (remote: RemoteVm, paths?: string[]) => void;
  /** The clipboard of a VM of an ESXi server. */
  text: (remote: RemoteVm) => void;
  guestTools: (remote: RemoteVm) => void;
  /** Sends files of this computer to the server itself. */
  sendFiles: (server: PveServer, paths: string[] | null) => void;
  /** Changes each time a file has arrived on a server. */
  sent: number;
  clone: (remote: RemoteVm) => void;
  /** To another node of its cluster. */
  migrate: (remotes: RemoteVm[]) => void;
  /** To another server of the same Datacenter Manager. */
  elsewhere: (remote: RemoteVm) => void;
  /** An action a plugin offers; asks first when it says so. */
  plugin: (offer: PluginOffer, server: PveServer, vm: PveVm | null) => void;
  /** On a storage of its server, now. */
  backup: (remotes: RemoteVm[]) => void;
  /** Locked, the server refuses to start, change or delete it. */
  lock: (remote: RemoteVm, locked: boolean) => void;
  toTemplate: (remote: RemoteVm) => void;
  remove: (remote: RemoteVm) => void;
  /** To this computer, in a folder of the library. */
  download: (remote: RemoteVm, folder?: string) => void;
  /** To a server: the one given, or one to choose. */
  copyTo: (sources: CopySource[], server?: PveServer) => void;
  refresh: () => void;
}

/** Null for a guest of LAN sharing: servers belong to the owner. */
export const PveContext = createContext<PveActions | null>(null);

export const usePve = () => useContext(PveContext);

/** The tab of a remote VM: "pve:<server>:<vmid>", never a UUID. */
export const remoteTab = (server: string, vmid: number) => `pve:${server}:${vmid}`;

/** The tab of a server itself. */
export const serverTab = (server: string) => `pve:${server}`;

export const isServerTab = (id: string) => /^pve:[^:]+$/.test(id);

export const isRemoteTab = (id: string) => id.startsWith("pve:");

export const findServer = (pve: PveActions | null, tab: string): PveServer | null =>
  pve?.servers.find((s) => serverTab(s.id) === tab) ?? null;

export function findRemote(pve: PveActions | null, tab: string): RemoteVm | null {
  if (!pve || !isRemoteTab(tab)) return null;
  const [, serverId, vmid] = tab.split(":");
  const server = pve.servers.find((s) => s.id === serverId);
  const vm = server && pve.vms.get(server.id)?.find((v) => v.vmid === Number(vmid));
  return server && vm ? { server, vm } : null;
}

/** Whether a server known through a manager is also in the list by itself. */
export const twin = (managed: string[], servers: PveServer[]) => {
  const there = managed.map((host) => host.toLowerCase());
  return servers.some((s) => !s.through && !s.manager && there.includes(s.host.toLowerCase()));
};

/** The same VM of a Datacenter Manager on its own server, when that one is signed in to as well. */
export function direct(
  remote: RemoteVm,
  pve: Pick<PveActions, "servers" | "vms">,
): RemoteVm | null {
  if (!isManagedId(remote.server.id) || remote.vm.container) return null;
  const { vmid, name } = remote.vm;
  for (const server of pve.servers) {
    if (server.through || server.manager || !server.connected || isEsxiId(server.id)) continue;
    if (isPluginId(server.id) || !twin(remote.server.hosts, [server])) continue;
    const vm = pve.vms.get(server.id)?.find((v) => v.vmid === vmid && v.name === name);
    if (vm && !vm.container) return { server, vm };
  }
  return null;
}

/** Whether a server of the list is also known through a manager. */
export const alsoManaged = (server: PveServer, servers: PveServer[]) =>
  servers.some(
    (s) =>
      (s.through !== "" || s.manager === "vcenter") &&
      s.hosts.some((host) => host.toLowerCase() === server.host.toLowerCase()),
  );

/** Whether VMs are copied to it: not through a manager, that hands no disk on. */
export const takesCopies = (server: PveServer) =>
  server.connected && !isPluginId(server.id) && !isManagedId(server.id);

/** Whether the disks of its VMs can be read: from Proxmox VE, it takes tools this system may lack. */
export const copiesFrom = (server: PveServer) =>
  takesCopies(server) && (isEsxiId(server.id) || features().remote_disk_copy);

/** Whether a VM of this server moves while it runs, and with its snapshots. */
export const followed = (server: PveServer) => !isPluginId(server.id) && features().follow_disks;

/** The address of the web interface of a server. */
export function webAddress(server: PveServer, vmid?: number): string {
  const host = server.host.includes(":") ? `[${server.host}]` : server.host;
  if (isManagedId(server.id)) return `https://${host}:${server.port}`;
  if (server.manager) return `https://${host}:${server.port}/ui`;
  if (isEsxiId(server.id)) {
    const at = vmid === undefined ? "" : `/vms/${vmid}`;
    return `https://${host}:${server.port}/ui/#/host${at}`;
  }
  const at = vmid === undefined ? "" : `/#v1:0:=qemu%2F${vmid}`;
  return `https://${host}:${server.port}${at}`;
}
