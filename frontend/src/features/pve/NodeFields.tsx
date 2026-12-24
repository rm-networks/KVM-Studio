import { useTranslation } from "react-i18next";
import { formatSize } from "../../i18n/units";

import type { NodeChoice } from "./useNode";
import { diskStorages } from "./useNode";

interface Props {
  choice: NodeChoice;
  storage: string;
  onStorage: (storage: string) => void;
  bridge: string;
  onBridge: (bridge: string) => void;
}

/** Where a VM goes on a server: node (when there are several), storage, bridge. In a .form. */
export function NodeFields({ choice, storage, onStorage, bridge, onBridge }: Props) {
  const { t } = useTranslation();
  const { nodes, node, setNode, resources } = choice;
  return (
    <>
      {nodes.length > 1 && (
        <>
          <label htmlFor="pve-node">{t("pve.node")}</label>
          <select id="pve-node" value={node} onChange={(e) => setNode(e.target.value)}>
            {nodes.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </>
      )}
      <label htmlFor="pve-storage">{t("pve.storage")}</label>
      <select
        id="pve-storage"
        value={storage}
        disabled={!resources}
        onChange={(e) => onStorage(e.target.value)}
      >
        {diskStorages(resources).map((s) => (
          <option key={s.name} value={s.name}>
            {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
          </option>
        ))}
      </select>
      <label htmlFor="pve-bridge">{t("pve.bridge")}</label>
      <select
        id="pve-bridge"
        value={bridge}
        disabled={!resources}
        onChange={(e) => onBridge(e.target.value)}
      >
        {(resources?.bridges ?? []).map((b) => (
          <option key={b}>{b}</option>
        ))}
        <option value="">{t("pve.noNetwork")}</option>
      </select>
    </>
  );
}
