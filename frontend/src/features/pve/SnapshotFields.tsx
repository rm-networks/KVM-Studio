import { useTranslation } from "react-i18next";

import { NAME, type NewSnapshot } from "./newSnapshot";
import type { RemoteVm } from "./pveContext";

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
