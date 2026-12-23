import { useTranslation } from "react-i18next";

import { NIC_MODELS } from "./useNode";

export interface NicValues {
  model: string;
  bridge: string;
  vlan: number | null;
  firewall: boolean;
  connected: boolean;
}

interface Props {
  nic: NicValues;
  bridges: string[];
  /** On ESXi the VLAN belongs to the network, and a card keeps its model. */
  esxi: boolean;
  onChange: (values: Partial<NicValues>) => void;
}

/** A network card of a remote VM. */
export function NicFields({ nic, bridges, esxi, onChange }: Props) {
  const { t } = useTranslation();
  return (
    <>
      <div className="form">
        <label htmlFor="pve-nic-bridge">{t("pve.bridge")}</label>
        <select
          id="pve-nic-bridge"
          value={nic.bridge}
          onChange={(e) => onChange({ bridge: e.target.value })}
        >
          {[...new Set([nic.bridge, ...bridges])].filter(Boolean).map((b) => (
            <option key={b}>{b}</option>
          ))}
          {!esxi && <option value="">{t("pve.noNetwork")}</option>}
        </select>
        <label htmlFor="pve-nic-model">{t("settings.model")}</label>
        <select
          id="pve-nic-model"
          value={nic.model}
          disabled={esxi}
          onChange={(e) => onChange({ model: e.target.value })}
        >
          {(esxi ? [nic.model] : NIC_MODELS).map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
        {!esxi && (
          <>
            {" "}
            <label htmlFor="pve-nic-vlan">{t("pve.vlan")}</label>
            <input
              id="pve-nic-vlan"
              type="number"
              min={1}
              max={4094}
              value={nic.vlan ?? ""}
              placeholder={t("pve.noVlan")}
              onChange={(e) => onChange({ vlan: Number(e.target.value) || null })}
            />
          </>
        )}
      </div>
      <label className="check">
        <input
          type="checkbox"
          checked={nic.connected}
          onChange={(e) => onChange({ connected: e.target.checked })}
        />
        {t("settings.connected")}
      </label>
      {!esxi && (
        <label className="check">
          <input
            type="checkbox"
            checked={nic.firewall}
            onChange={(e) => onChange({ firewall: e.target.checked })}
          />
          {t("pve.firewall")}
        </label>
      )}
    </>
  );
}
