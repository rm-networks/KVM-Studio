import { useTranslation } from "react-i18next";

import type { PveServer } from "../../api/client";
import { openLink } from "../../platform/links";
import { shownName } from "./address";
import { usePve, webAddress } from "./pveContext";

/** The page of a Datacenter Manager: the servers it knows. */
export function ManagerTab({ server }: { server: PveServer }) {
  const { t } = useTranslation();
  const pve = usePve();
  if (!pve) return null;
  const known = pve.servers.filter((s) => s.through === server.id);
  return (
    <div className="server-tab">
      <div className="server-head">
        <h1 title={server.host}>{shownName(server)}</h1>
        <div className="server-buttons">
          <button type="button" className="button" onClick={() => openLink(webAddress(server))}>
            {t("pve.openWeb")}
          </button>
        </div>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.server")}</th>
            <th>{t("pdm.vms")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {known.map((s) => (
            <tr key={s.id} onDoubleClick={() => pve.openServer(s)}>
              <td>{s.name}</td>
              <td>{pve.vms.get(s.id)?.length ?? ""}</td>
              <td>
                <button type="button" className="button" onClick={() => pve.openServer(s)}>
                  {t("menu.openTab")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {known.length === 0 && <p className="muted">{t("pdm.none")}</p>}
    </div>
  );
}
