import { useSyncExternalStore } from "react";

import { api, isPluginId, pluginOf, type PluginInfo } from "../../api/client";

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
