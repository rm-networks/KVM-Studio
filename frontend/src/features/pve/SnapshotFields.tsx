import { useTranslation } from "react-i18next";

import type { RemoteVm } from "./pveContext";

/** What the servers accept as the name of a snapshot. */
export const NAME = /^[A-Za-z][A-Za-z0-9_-]{1,39}$/;

export interface NewSnapshot {
  name: string;
  description: string;
  memory: boolean;
}

export const NOTHING: NewSnapshot = { name: "", description: "", memory: false };

interface Props {
  remote: RemoteVm;
  value: NewSnapshot;
  onChange: (value: NewSnapshot) => void;
}

/** Name, description and memory of a new snapshot of a VM of a server. */
export function SnapshotFields({ remote: { vm }, value, onChange }: Props) {
  const { t } = useTranslation();
  const on = vm.state === "running" || vm.state === "paused";
  return (
    <>
      <div className="form">
        <label htmlFor="pve-snap-name">{t("snapshots.name")}</label>
        <input
          id="pve-snap-name"
          type="text"
          value={value.name}
          maxLength={40}
          onChange={(e) => onChange({ ...value, name: e.target.value })}
        />
        <label htmlFor="pve-snap-text">{t("snapshots.description")}</label>
        <input
          id="pve-snap-text"
          type="text"
          value={value.description}
          onChange={(e) => onChange({ ...value, description: e.target.value })}
        />
      </div>
      {value.name !== "" && !NAME.test(value.name) && (
        <p className="field-error">{t("errors.pve.bad_snapshot_name")}</p>
      )}
      {on && !vm.container && (
        <label className="check">
          <input
            type="checkbox"
            checked={value.memory}
            onChange={(e) => onChange({ ...value, memory: e.target.checked })}
          />
          {t("snapshots.memory")}
        </label>
      )}
    </>
  );
}
