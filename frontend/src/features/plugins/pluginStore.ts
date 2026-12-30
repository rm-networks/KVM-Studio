import { useSyncExternalStore } from "react";

import {
  api,
  isEsxiId,
  isPluginId,
  pluginOf,
  type PluginInfo,
  type PluginPlace,
  type PveServer,
} from "../../api/client";

// What the plugins that are on bring, for the menus and the server views.
let plugins: PluginInfo[] = [];
const listeners = new Set<() => void>();

export function setPlugins(found: PluginInfo[]): void {
  plugins = found;
  for (const tell of listeners) tell();
}

/** Read at the start and after each change; without an answer, no plugin. */
export async function readPlugins(): Promise<PluginInfo[]> {
  const { plugins: found } = await api.plugins();
  setPlugins(found);
  return found;
}

function subscribe(tell: () => void): () => void {
  listeners.add(tell);
  return () => listeners.delete(tell);
}

const activeOf = (list: PluginInfo[]) => list.filter((p) => p.status === "on");

export function usePlugins(): PluginInfo[] {
  return activeOf(useSyncExternalStore(subscribe, () => plugins));
}

/** Whether a server can do this; true for the servers KVM Studio knows by itself. */
export function serverDoes(server: string, action: string): boolean {
  if (!isPluginId(server)) return true;
  const kind = plugins.find((p) => p.id === pluginOf(server))?.server_type;
  return kind?.actions.includes(action) ?? false;
}

export interface PluginOffer {
  plugin: string;
  number: number;
  name: string;
  confirm: string;
  button: boolean;
}

export interface OpenWindow {
  plugin: string;
  number: number;
  name: string;
  width: number;
  height: number;
  place: PluginPlace;
  /** What it was opened on, for the page. */
  vm?: { name: string; state: string };
  server?: { name: string; host: string };
}

type WindowInfo = PluginInfo["windows"][number];
export type WindowOffer = WindowInfo & { plugin: string; number: number };

const holds = (list: string[], ...values: string[]) =>
  list.length === 0 || values.some((v) => list.includes(v));

const windowsOn = (on: WindowInfo["on"]): WindowOffer[] =>
  activeOf(plugins).flatMap((plugin) =>
    plugin.windows.flatMap((window, number) =>
      window.on === on ? [{ ...window, plugin: plugin.id, number }] : [],
    ),
  );

/** The windows of the plugins that are about no VM and no server. */
export const appWindows = () => windowsOn("app");

/** Those about a VM of this computer. */
export const vmWindows = (state: string) =>
  windowsOn("vm").filter((window) => holds(window.states, state));

let opened: OpenWindow | null = null;

export function openPluginWindow(window: OpenWindow | null): void {
  opened = window;
  for (const tell of listeners) tell();
}

export const usePluginWindow = () => useSyncExternalStore(subscribe, () => opened);

function where(server: PveServer, silent: boolean, vm: { state: string } | null) {
  const kind = isPluginId(server.id) ? "plugin" : isEsxiId(server.id) ? "esxi" : "proxmox";
  const state =
    vm?.state ?? (!server.connected ? "disconnected" : silent ? "unreachable" : "connected");
  return (offer: { kinds: string[]; servers: string[]; states: string[] }) =>
    holds(offer.kinds, kind) &&
    holds(offer.servers, server.host, server.name) &&
    holds(offer.states, state);
}

/** The windows of the plugins about a server, or about one of its VMs. */
export const serverWindows = (
  server: PveServer,
  silent: boolean,
  vm: { state: string } | null,
): WindowOffer[] => windowsOn(vm ? "server_vm" : "server").filter(where(server, silent, vm));

/** What the plugins offer on a server, or on one of its VMs. */
export function pluginOffers(
  server: PveServer,
  silent: boolean,
  vm: { state: string } | null,
): PluginOffer[] {
  const offered = where(server, silent, vm);
  return activeOf(plugins).flatMap((plugin) =>
    plugin.server_actions.flatMap((action, number) =>
      (action.on === "vm") === (vm !== null) && offered(action)
        ? [{ ...action, plugin: plugin.id, number }]
        : [],
    ),
  );
}
