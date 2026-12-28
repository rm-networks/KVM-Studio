import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { PveNode } from "../../api/client";
import { formatSize } from "../../i18n/units";

interface Props {
  /** "storage:name": where it is. */
  volume: string;
  storages: PveNode["storages"];
  busy: boolean;
  onMove: (storage: string, format: "raw" | "qcow2" | null) => void;
}

/** Puts a disk on another storage of its server; the VM may be running. */
export function MoveDisk({ volume, storages, busy, onMove }: Props) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState("");
  const [format, setFormat] = useState<"raw" | "qcow2" | "">("");
  const others = storages.filter((s) => s.name !== volume.split(":")[0]);
  const target = others.find((s) => s.name === chosen) ?? others[0];
  if (!target) return null;
  return (
    <>
      <div className="form">
        <label htmlFor="move-disk">{t("pve.moveDisk")}</label>
        <select id="move-disk" value={target.name} onChange={(e) => setChosen(e.target.value)}>
          {others.map((s) => (
            <option key={s.name} value={s.name}>
              {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
            </option>
          ))}
        </select>
        <label htmlFor="move-format">{t("pve.format")}</label>
        <select
          id="move-format"
          value={format}
          onChange={(e) => setFormat(e.target.value as typeof format)}
        >
          <option value="">{t("pve.formatAuto")}</option>
          {["qcow2", "raw"].map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </div>
      <button
        type="button"
        className="button"
        disabled={busy}
        onClick={() => onMove(target.name, format || null)}
      >
        {t("pve.move")}
      </button>
    </>
  );
}
