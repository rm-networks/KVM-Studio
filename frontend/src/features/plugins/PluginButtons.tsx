import type { PveServer, PveVm } from "../../api/client";
import { usePve } from "../pve/pveContext";
import { pluginOffers, usePlugins } from "./pluginStore";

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
  return pluginOffers(server, pve.away.has(server.id), vm)
    .filter((offer) => offer.button)
    .map((offer) => (
      <button
        key={`${offer.plugin} ${offer.number}`}
        type="button"
        className={className}
        onClick={() => pve.plugin(offer, server, vm)}
      >
        {offer.name}
      </button>
    ));
}
