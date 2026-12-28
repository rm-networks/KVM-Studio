import { useSyncExternalStore } from "react";

import {
  api,
  isEsxiId,
  isPluginId,
  pluginOf,
  type PluginInfo,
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

/** What the plugins offer on a server, or on one of its VMs. */
export function pluginOffers(
  server: PveServer,
  silent: boolean,
  vm: { state: string } | null,
): PluginOffer[] {
  const kind = isPluginId(server.id) ? "plugin" : isEsxiId(server.id) ? "esxi" : "proxmox";
  const state =
    vm?.state ?? (!server.connected ? "disconnected" : silent ? "unreachable" : "connected");
  const holds = (list: string[], ...values: string[]) =>
    list.length === 0 || values.some((v) => list.includes(v));
  return activeOf(plugins).flatMap((plugin) =>
    plugin.server_actions.flatMap((action, number) =>
      (action.on === "vm") === (vm !== null) &&
      holds(action.kinds, kind) &&
      holds(action.servers, server.host, server.name) &&
      holds(action.states, state)
        ? [{ ...action, plugin: plugin.id, number }]
        : [],
    ),
  );
}
