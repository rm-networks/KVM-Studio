import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveCreate, type PveServer, type PveVm } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { MemoryField } from "../../components/MemoryField";
import { useNotifier } from "../../components/notifier";
import { NodeFields } from "./NodeFields";
import { diskStorages, isRemoteName, useNode } from "./useNode";

type OsType = NonNullable<PveCreate["ostype"]>;

interface Preset {
  memory: number;
  cores: number;
  disk: number;
  bus: PveCreate["bus"];
  nic: PveCreate["nic_model"];
  uefi: boolean;
  /** Windows 11 asks for both. */
  secure: boolean;
}

const LINUX: Preset = {
  memory: 2048,
  cores: 2,
  disk: 32,
  bus: "scsi",
  nic: "virtio",
  uefi: false,
  secure: false,
};
// Windows has no virtio driver while it installs: SATA and an Intel card.
const WINDOWS: Preset = { ...LINUX, memory: 4096, disk: 64, bus: "sata", nic: "e1000e" };
const PRESETS: Record<OsType, Preset> = {
  l26: LINUX,
  win11: { ...WINDOWS, uefi: true, secure: true },
  win10: WINDOWS,
  win8: WINDOWS,
  win7: WINDOWS,
  other: { ...LINUX, bus: "sata", nic: "e1000" },
};
const SYSTEMS: OsType[] = ["l26", "win11", "win10", "win7", "other"];

interface Props {
  server: PveServer;
  onCreated: (vm: PveVm) => void;
  onClose: () => void;
}

/** A new VM on a server: one page, with what suits the system already chosen. */
export function CreateDialog({ server, onCreated, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const choice = useNode(server.id);
  const { resources } = choice;
  const [name, setName] = useState("");
  const [ostype, setOstype] = useState<OsType>("l26");
  const [iso, setIso] = useState("");
  const [memory, setMemory] = useState(LINUX.memory);
  const [cores, setCores] = useState(LINUX.cores);
  const [disk, setDisk] = useState(LINUX.disk);
  const [uefi, setUefi] = useState(LINUX.uefi);
  const [secure, setSecure] = useState(LINUX.secure);
  const [start, setStart] = useState(true);
  const [storage, setStorage] = useState<string>();
  const [bridge, setBridge] = useState<string>();
  const [busy, setBusy] = useState(false);
  const storages = diskStorages(resources);
  const into = storages.find((s) => s.name === storage)?.name ?? storages[0]?.name ?? "";
  const plug = bridge ?? resources?.bridges[0] ?? "";
  const ready =
    resources && into && isRemoteName(name) && cores >= 1 && disk >= 1 && memory >= 16 && !busy;

  const choose = (os: OsType) => {
    const preset = PRESETS[os];
    setOstype(os);
    setMemory(preset.memory);
    setCores(preset.cores);
    setDisk(preset.disk);
    setUefi(preset.uefi);
    setSecure(preset.secure);
  };
  const submit = () => {
    setBusy(true);
    api
      .pveCreate(server.id, {
        node: choice.node,
        name,
        ostype,
        memory_mib: memory,
        cores,
        storage: into,
        disk_gib: disk,
        bus: PRESETS[ostype].bus,
        bridge: plug || null,
        nic_model: PRESETS[ostype].nic,
        iso: iso || null,
        uefi,
        secure_boot: uefi && secure,
        tpm: uefi && secure,
        start,
      })
      .then(onCreated, (err: unknown) => {
        setBusy(false);
        notifyError(t("pve.createTitle", { host: server.host }), err);
      });
  };

  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.createTitle", { host: server.host })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready}
            onClick={submit}
          >
            {t(busy ? "pve.creating" : "pve.create")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {choice.error && <ErrorMessage error={choice.error} />}
      <div className="form">
        <label htmlFor="pve-new-name">{t("pve.name")}</label>
        <input
          id="pve-new-name"
          type="text"
          value={name}
          maxLength={255}
          onChange={(e) => setName(e.target.value)}
        />
        <label htmlFor="pve-os">{t("pve.system")}</label>
        <select id="pve-os" value={ostype} onChange={(e) => choose(e.target.value as OsType)}>
          {SYSTEMS.map((os) => (
            <option key={os} value={os}>
              {t(`pve.os.${os}`)}
            </option>
          ))}
        </select>
        <label htmlFor="pve-iso">{t("pve.iso")}</label>
        <select
          id="pve-iso"
          value={iso}
          disabled={!resources}
          onChange={(e) => setIso(e.target.value)}
        >
          <option value="">{t("pve.noIso")}</option>
          {resources?.isos.map((volume) => (
            <option key={volume} value={volume}>
              {volume.slice(volume.lastIndexOf("/") + 1)}
            </option>
          ))}
        </select>
        <span>{t("summary.memory")}</span>
        <MemoryField
          value={memory}
          onChange={setMemory}
          hostMib={resources?.memory_mib}
          label={t("summary.memory")}
        />
        <label htmlFor="pve-cores">{t("summary.processors")}</label>
        <input
          id="pve-cores"
          type="number"
          min={1}
          max={resources?.cpus}
          value={cores || ""}
          onChange={(e) => setCores(Number(e.target.value))}
        />
        <label htmlFor="pve-disk">{t("pve.diskSize")}</label>
        <input
          id="pve-disk"
          type="number"
          min={1}
          value={disk || ""}
          onChange={(e) => setDisk(Number(e.target.value))}
        />
        <NodeFields
          choice={choice}
          storage={into}
          onStorage={setStorage}
          bridge={plug}
          onBridge={setBridge}
        />
      </div>
      <label className="check">
        <input type="checkbox" checked={uefi} onChange={(e) => setUefi(e.target.checked)} />
        {t("pve.uefi")}
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={uefi && secure}
          disabled={!uefi}
          onChange={(e) => setSecure(e.target.checked)}
        />
        {t("pve.secureBoot")}
      </label>
      <label className="check">
        <input type="checkbox" checked={start} onChange={(e) => setStart(e.target.checked)} />
        {t("pve.startAfter")}
      </label>
      {name !== "" && !isRemoteName(name) && (
        <p className="field-error">{t("errors.pve.bad_name")}</p>
      )}
    </Dialog>
  );
}
