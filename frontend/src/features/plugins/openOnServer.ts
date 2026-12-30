import type { PveServer } from "../../api/client";
import { shownName } from "../pve/address";
import { openPluginWindow, type WindowOffer } from "./pluginStore";

/** Opens a window of a plugin about a server, or about one of its VMs. */
export function openOnServer(
  offer: WindowOffer,
  server: PveServer,
  vm: { vmid: number; name: string; state: string } | null,
  silent: boolean,
): void {
  openPluginWindow({
    ...offer,
    place: { server: server.id, vmid: vm?.vmid ?? null, unreachable: silent },
    server: { name: shownName(server), host: server.host },
    vm: vm ? { name: vm.name, state: vm.state } : undefined,
  });
}
