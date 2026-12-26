import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, isEsxiId, type PveCreate, type PveServer, type PveVm } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { MemoryField } from "../../components/MemoryField";
import { useNotifier } from "../../components/notifier";
import { shownName } from "./address";
import { NodeFields } from "./NodeFields";
import {
  BUSES,
  ESXI_BUSES,
  ESXI_NICS,
  CPU_MODELS,
  DISPLAYS,
  NIC_MODELS,
  diskStorages,
  isEsxiName,
  isRemoteName,
  useNode,
} from "./useNode";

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

/** What a VM is fine without: null leaves it to the preset or to the server. */
const ADVANCED = {
  vmid: null as number | null,
  pool: "",
  sockets: 1,
  cpu: "x86-64-v2-AES",
  machine: "q35" as PveCreate["machine"],
  display: null as string | null,
  bus: null as PveCreate["bus"] | null,
  nic: null as PveCreate["nic_model"] | null,
  vlan: null as number | null,
  firewall: false,
  discard: true,
  ssd: false,
  agent: true,
  autostart: false,
  tags: "",
  notes: "",
};
type Advanced = typeof ADVANCED;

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
  const esxi = isEsxiId(server.id);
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
  const [more, setMore] = useState<Advanced>(ADVANCED);
  const [busy, setBusy] = useState(false);
  const storages = diskStorages(resources);
  const into = storages.find((s) => s.name === storage)?.name ?? storages[0]?.name ?? "";
  const plug = bridge ?? resources?.bridges[0] ?? "";
  const named = esxi ? isEsxiName(name) : isRemoteName(name);
  // Linux has the driver of the fast card; ESXi has its own.
  const presetNic = esxi && ostype === "l26" ? "vmxnet3" : PRESETS[ostype].nic;
  const ready = resources && into && named && cores >= 1 && disk >= 1 && memory >= 16 && !busy;

  const choose = (os: OsType) => {
    const preset = PRESETS[os];
    setOstype(os);
    setMemory(preset.memory);
    setCores(preset.cores);
    setDisk(preset.disk);
    setUefi(preset.uefi);
    setSecure(preset.secure);
  };
  // Its pointer follows the mouse at once; Windows has no driver for it at first.
  const display = more.display ?? (ostype === "l26" ? "virtio" : "std");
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
        bus: more.bus ?? PRESETS[ostype].bus,
        bridge: plug || null,
        nic_model: more.nic ?? presetNic,
        iso: iso || null,
        uefi,
        secure_boot: !esxi && uefi && secure,
        tpm: !esxi && uefi && secure,
        start,
        vmid: more.vmid,
        pool: more.pool || null,
        sockets: more.sockets,
        cpu: more.cpu,
        machine: more.machine,
        display,
        disk_format: null,
        discard: more.discard,
        ssd: more.ssd,
        vlan: more.vlan,
        firewall: more.firewall,
        agent: more.agent,
        autostart: more.autostart,
        tags: more.tags
          .toLowerCase()
          .split(/[\s,;]+/)
          .filter(Boolean),
        notes: more.notes,
      })
      .then(onCreated, (err: unknown) => {
        setBusy(false);
        notifyError(t("pve.createTitle", { host: shownName(server) }), err);
      });
  };

  const set = (values: Partial<Advanced>) => setMore({ ...more, ...values });
  const pick = (
    key: "pool" | "machine" | "display" | "bus" | "nic",
    label: string,
    value: string,
    options: [string, string][],
  ) => (
    <>
      <label htmlFor={`pve-more-${key}`}>{label}</label>
      <select id={`pve-more-${key}`} value={value} onChange={(e) => set({ [key]: e.target.value })}>
        {options.map(([id, text]) => (
          <option key={id} value={id}>
            {text}
          </option>
        ))}
      </select>
    </>
  );
  const number = (key: "vmid" | "vlan" | "sockets", label: string, hint?: string) => (
    <>
      <label htmlFor={`pve-more-${key}`}>{label}</label>
      <input
        id={`pve-more-${key}`}
        type="number"
        min={key === "vmid" ? 100 : 1}
        value={more[key] ?? ""}
        placeholder={hint}
        onChange={(e) => set({ [key]: Number(e.target.value) || (key === "sockets" ? 1 : null) })}
      />
    </>
  );
  const flag = (key: "discard" | "ssd" | "firewall" | "agent" | "autostart", label: string) => (
    <label className="check">
      <input
        type="checkbox"
        checked={more[key]}
        onChange={(e) => set({ [key]: e.target.checked })}
      />
      {label}
    </label>
  );

  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.createTitle", { host: shownName(server) })}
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
        <label htmlFor="pve-cores">{t(more.sockets > 1 ? "pve.cores" : "cpu.cores")}</label>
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
      {!esxi && (
        <label className="check">
          <input
            type="checkbox"
            checked={uefi && secure}
            disabled={!uefi}
            onChange={(e) => setSecure(e.target.checked)}
          />
          {t("pve.secureBoot")}
        </label>
      )}
      <label className="check">
        <input type="checkbox" checked={start} onChange={(e) => setStart(e.target.checked)} />
        {t("pve.startAfter")}
      </label>
      <details className="pve-more">
        <summary>{t("pve.advanced")}</summary>
        <div className="form">
          {!esxi && (
            <>
              {" "}
              {number("vmid", t("pve.vmid"), resources ? String(resources.next_id) : undefined)}
              {resources && resources.pools.length > 0
                ? pick("pool", t("pve.pool"), more.pool, [
                    ["", t("pve.noPool")],
                    ...resources.pools.map((p): [string, string] => [p, p]),
                  ])
                : null}
            </>
          )}
          {number("sockets", t("pve.sockets"))}
          {!esxi && (
            <>
              {" "}
              <label htmlFor="pve-more-cpu">{t("pve.cpuType")}</label>
              <input
                id="pve-more-cpu"
                type="text"
                list="pve-more-cpus"
                value={more.cpu}
                onChange={(e) => set({ cpu: e.target.value })}
              />
              <datalist id="pve-more-cpus">
                {[...CPU_MODELS, ...(resources?.cpu_models ?? [])].map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
              {pick("machine", t("pve.machine"), more.machine, [
                ["q35", "q35"],
                ["i440fx", "i440fx"],
              ])}
              {pick(
                "display",
                t("pve.display"),
                display,
                DISPLAYS.map((d) => [d, t(`pve.displays.${d}`)]),
              )}
            </>
          )}
          {pick(
            "bus",
            t("pve.bus"),
            more.bus ?? PRESETS[ostype].bus,
            (esxi ? ESXI_BUSES : BUSES).map((b) => [b, t(`wizard.bus.${b}`)]),
          )}
          {pick(
            "nic",
            t("settings.model"),
            more.nic ?? presetNic,
            (esxi ? ESXI_NICS : NIC_MODELS).map((m) => [m, m]),
          )}
          {!esxi && (
            <>
              {" "}
              {number("vlan", t("pve.vlan"), t("pve.noVlan"))}
              <label htmlFor="pve-more-tags">{t("pve.tags")}</label>
              <input
                id="pve-more-tags"
                type="text"
                value={more.tags}
                onChange={(e) => set({ tags: e.target.value })}
              />
            </>
          )}
          <label htmlFor="pve-more-notes">{t("pve.notes")}</label>
          <input
            id="pve-more-notes"
            type="text"
            value={more.notes}
            onChange={(e) => set({ notes: e.target.value })}
          />
        </div>
        {!esxi && (
          <>
            {" "}
            {flag("discard", t("pve.discard"))}
            {flag("ssd", t("pve.ssd"))}
            {flag("firewall", t("pve.firewall"))}
            {flag("agent", t("pve.option.agent"))}
            {flag("autostart", t("pve.option.autostart"))}
          </>
        )}
      </details>
      {name !== "" && !named && (
        <p className="field-error">{t(esxi ? "errors.esxi.bad_name" : "errors.pve.bad_name")}</p>
      )}
    </Dialog>
  );
}
