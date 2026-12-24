import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { PveDiskCreate, PveDrive, PveNode } from "../../api/client";
import { formatSize } from "../../i18n/units";
import { Dialog } from "../../components/Dialog";
import { BUSES, ESXI_BUSES, diskStorages } from "./useNode";

type Bus = PveDiskCreate["bus"];
type NewDisk = Omit<PveDiskCreate, "digest">;

export function AddRemoteDisk({
  node,
  esxi,
  onAdd,
  onClose,
}: {
  node: PveNode;
  esxi: boolean;
  onAdd: (disk: NewDisk) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const storages = diskStorages(node);
  const [disk, setDisk] = useState<NewDisk>({
    bus: "scsi",
    storage: storages[0]?.name ?? "",
    size_gib: 32,
    format: null,
    discard: true,
    ssd: false,
  });
  const set = (values: Partial<NewDisk>) => setDisk({ ...disk, ...values });
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("settings.addDiskTitle")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!disk.storage || disk.size_gib < 1}
            onClick={() => onAdd(disk)}
          >
            {t("settings.addDiskOk")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <div className="form">
        <label htmlFor="pve-add-storage">{t("pve.storage")}</label>
        <select
          id="pve-add-storage"
          value={disk.storage}
          onChange={(e) => set({ storage: e.target.value })}
        >
          {storages.map((s) => (
            <option key={s.name} value={s.name}>
              {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
            </option>
          ))}
        </select>
        <label htmlFor="pve-add-size">{t("pve.diskSize")}</label>
        <input
          id="pve-add-size"
          type="number"
          min={1}
          value={disk.size_gib || ""}
          onChange={(e) => set({ size_gib: Number(e.target.value) })}
        />
        <label htmlFor="pve-add-bus">{t("pve.bus")}</label>
        <select
          id="pve-add-bus"
          value={disk.bus}
          onChange={(e) => set({ bus: e.target.value as Bus })}
        >
          {(esxi ? ESXI_BUSES : BUSES).map((b) => (
            <option key={b} value={b}>
              {t(`wizard.bus.${b}`)}
            </option>
          ))}
        </select>
      </div>
      {!esxi && (
        <>
          {" "}
          <label className="check">
            <input
              type="checkbox"
              checked={disk.discard}
              onChange={(e) => set({ discard: e.target.checked })}
            />
            {t("pve.discard")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={disk.ssd && disk.bus !== "virtio"}
              disabled={disk.bus === "virtio"}
              onChange={(e) => set({ ssd: e.target.checked })}
            />
            {t("pve.ssd")}
          </label>
        </>
      )}
    </Dialog>
  );
}

export function RemoveRemoteDrive({
  name,
  drive,
  esxi,
  onRemove,
  onClose,
}: {
  name: string;
  /** Null for a network card. */
  drive: PveDrive | null;
  esxi: boolean;
  onRemove: (erase: boolean) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  // An unused disk is only here to be plugged again or erased.
  const unused = drive?.kind === "unused";
  const data = drive !== null && drive.kind !== "cdrom";
  const [erase, setErase] = useState(unused);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.removeTitle", { name })}
      buttons={
        <>
          <button type="button" className="button button-danger" onClick={() => onRemove(erase)}>
            {t(erase ? "pve.eraseDisk" : "settings.remove")}
          </button>
          <button type="button" className="button" autoFocus onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p>{t(unused ? "pve.eraseConfirm" : "pve.removeConfirm", { name })}</p>
      {data && !unused && (
        <label className="check">
          <input type="checkbox" checked={erase} onChange={(e) => setErase(e.target.checked)} />
          {t("pve.alsoErase", { volume: drive.volume })}
        </label>
      )}
      {data && !erase && <p className="muted">{t(esxi ? "esxi.keptFile" : "pve.keptUnused")}</p>}
    </Dialog>
  );
}
