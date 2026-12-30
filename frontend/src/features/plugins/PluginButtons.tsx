import type { PveServer, PveVm } from "../../api/client";
import { usePve } from "../pve/pveContext";
import { pluginOffers, serverWindows, usePlugins } from "./pluginStore";
import { openOnServer } from "./openOnServer";

/** The actions of plugins that asked for a button on the page of a server or of its VM. */
export function PluginButtons({
  server,
  vm = null,
  className = "button",
}: {
  server: PveServer;
  vm?: PveVm | null;
  className?: string;
}) {
  const pve = usePve();
  usePlugins();
  if (!pve) return null;
  const silent = pve.away.has(server.id);
  const buttons = [
    ...pluginOffers(server, silent, vm).map((offer) => ({
      ...offer,
      kind: "action",
      run: () => pve.plugin(offer, server, vm),
    })),
    ...serverWindows(server, silent, vm).map((offer) => ({
      ...offer,
      kind: "window",
      run: () => openOnServer(offer, server, vm, silent),
    })),
  ];
  return buttons
    .filter((offer) => offer.button)
    .map((offer) => (
      <button
        key={`${offer.plugin} ${offer.kind} ${offer.number}`}
        type="button"
        className={className}
        onClick={offer.run}
      >
        {offer.name}
      </button>
    ));
}
