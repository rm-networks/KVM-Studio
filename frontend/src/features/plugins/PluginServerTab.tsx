import { useTranslation } from "react-i18next";

import type { PveServer } from "../../api/client";
import { formatMemory } from "../../i18n/units";
import { shownName } from "../pve/address";
import { usePve } from "../pve/pveContext";
import { remoteAllows } from "../pve/pveMenu";
import { PluginButtons } from "./PluginButtons";

/** The page of a server of a plugin: its VMs, and what the plugin can do with them. */
export function PluginServerTab({ server }: { server: PveServer }) {
  const { t } = useTranslation();
  const pve = usePve();
  if (!pve) return null;
  const vms = pve.vms.get(server.id) ?? [];
  return (
    <div className="server-tab">
      <div className="server-head">
        <h1 title={server.host}>{shownName(server)}</h1>
        <span className="muted">{server.host}</span>
        <PluginButtons server={server} />
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.name")}</th>
            <th>{t("plugins.state")}</th>
            <th>{t("plugins.processors")}</th>
            <th>{t("plugins.memory")}</th>
            <th aria-label={t("menu.power")} />
          </tr>
        </thead>
        <tbody>
          {vms.map((vm) => {
            const remote = { server, vm };
            const action = vm.state === "running" ? "shutdown" : "start";
            return (
              <tr key={vm.vmid} onDoubleClick={() => pve.openTab(remote)}>
                <td>{vm.name}</td>
                <td>{t(`state.${vm.state}`)}</td>
                <td>{vm.vcpus || ""}</td>
                <td>{vm.memory_mib ? formatMemory(vm.memory_mib) : ""}</td>
                <td>
                  <button
                    type="button"
                    className="button"
                    disabled={!remoteAllows(remote, action)}
                    onClick={() => pve.power(remote, action)}
                  >
                    {t(`power.${action}`)}
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {vms.length === 0 && <p className="muted">{t("plugins.noVm")}</p>}
    </div>
  );
}
