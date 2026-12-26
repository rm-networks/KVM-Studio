import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import {
  Cpu,
  CircuitBoard,
  Disc3,
  FolderSymlink,
  HardDrive,
  MemoryStick,
  Network as NetworkIcon,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  api,
  isPeerId,
  type Passthrough,
  type Hardware,
  type HardwareNic,
  type HostCapabilities,
  type Network,
  type NicChange,
  type VmOptions,
  type VmSummary,
} from "../../api/client";
import { formatMemory } from "../../i18n/units";
import { Dialog } from "../../components/Dialog";
import { CpuField } from "../../components/CpuField";
import { type CpuShape, isValidCpu } from "../../components/cpuShape";
import { MemoryField } from "../../components/MemoryField";
import { useCpuText } from "../../components/useCoresOf";
import { nominalHost } from "../../components/memorySizes";
import { useNotifier } from "../../components/notifier";
import { features } from "../../platform/features";
import { baseName } from "../../platform/paths";
import { NetworkOptions } from "../../components/NetworkOptions";
import { IsoPicker } from "../iso-picker/IsoPicker";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { OptionsTab } from "./OptionsTab";
import { type OptionsDraft, draftOf, optionsChange, risky } from "./optionsDraft";
import { AddDiskDialog } from "./AddDiskDialog";
import { AddFolderDialog } from "./AddFolderDialog";
import { AddPciDialog } from "./AddPciDialog";
import { DiskPanel } from "./DiskPanel";
import { RemoveDiskDialog } from "./RemoveDiskDialog";
import "./VmSettings.css";

type Selection =
  | { kind: "memory" }
  | { kind: "cpu" }
  | { kind: "disk"; target: string }
  | { kind: "cdrom"; target: string }
  | { kind: "nic"; mac: string }
  | { kind: "folder"; name: string }
  | { kind: "pci"; address: string };

const NOTHING: Passthrough = { pci: [], folders: [] };

const CONFIRM = {
  nic: "settings.confirmRemoveNic",
  cdrom: "settings.confirmRemoveCdrom",
  folder: "folders.confirmRemove",
  pci: "pci.confirmRemove",
};

interface NicEdit {
  network: string | null;
  model: string;
  connected: boolean;
}

function fileName(path: string | null): string | null {
  return path ? baseName(path) : null;
}

interface Props {
  vm: VmSummary;
  /** False for a guest of LAN sharing: nothing of this computer goes to a VM. */
  owner?: boolean;
  onClose: () => void;
}

export function VmSettings({ vm, owner = true, onClose }: Props) {
  const { t } = useTranslation();
  const cpuText = useCpuText();
  const { notify, notifyError } = useNotifier();
  const [hw, setHw] = useState<Hardware | null>(null);
  const [host, setHost] = useState<HostCapabilities | null>(null);
  const [networks, setNetworks] = useState<Network[]>([]);
  const [selection, setSelection] = useState<Selection>({ kind: "memory" });
  const [memory, setMemory] = useState(0);
  const [cpu, setCpu] = useState<CpuShape>({ vcpus: 0, threads: 1 });
  const [nicEdits, setNicEdits] = useState<Record<string, NicEdit>>({});
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Selection | null>(null);
  const [addingDisk, setAddingDisk] = useState(false);
  const mine = owner && !isPeerId(vm.uuid) && (features().pci || features().shared_folders);
  const [given, setGiven] = useState<Passthrough>(NOTHING);
  const [adding, setAdding] = useState<"folder" | "pci" | null>(null);
  const [tab, setTab] = useState<"hardware" | "options">("hardware");
  const [opts, setOpts] = useState<VmOptions | null>(null);
  const [optDraft, setOptDraft] = useState<OptionsDraft | null>(null);
  // Risky firmware or TPM change waiting for a confirmation; close: from OK.
  const [confirmRisky, setConfirmRisky] = useState<{ close: boolean } | null>(null);

  const receive = useCallback((data: Hardware) => {
    setHw(data);
    setMemory(data.memory_mib);
    setCpu({ vcpus: data.vcpus, threads: data.threads });
    setNicEdits({});
  }, []);

  const receiveOptions = useCallback((data: VmOptions) => {
    setOpts(data);
    setOptDraft(draftOf(data));
  }, []);

  const reload = useCallback(
    () =>
      Promise.all([
        api.hardware(vm.uuid),
        api.options(vm.uuid),
        mine ? api.passthrough(vm.uuid) : NOTHING,
      ])
        .then(([h, o, g]) => {
          receive(h);
          receiveOptions(o);
          setGiven(g);
        })
        .catch((err: unknown) => notifyError(t("settings.title", { name: vm.name }), err)),
    [vm.uuid, vm.name, mine, receive, receiveOptions, notifyError, t],
  );

  // The texts change identity whenever the preferences are saved, from this
  // window or another one: the first load must not run again then, it would
  // throw away the changes being made in the dialog.
  const loadFailed = useRef<(err: unknown) => void>(() => undefined);
  useEffect(() => {
    loadFailed.current = (err) => notifyError(t("settings.title", { name: vm.name }), err);
  });

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      api.hardware(vm.uuid),
      api.host(vm.uuid),
      api.networks(vm.uuid),
      api.options(vm.uuid),
      mine ? api.passthrough(vm.uuid) : NOTHING,
    ])
      .then(([h, caps, nets, o, g]) => {
        if (cancelled) return;
        receive(h);
        receiveOptions(o);
        setGiven(g);
        setHost(caps);
        setNetworks(nets);
      })
      .catch((err: unknown) => !cancelled && loadFailed.current(err));
    return () => {
      cancelled = true;
    };
  }, [vm.uuid, mine, receive, receiveOptions]);

  const nicOf = (n: HardwareNic): NicEdit =>
    nicEdits[n.mac] ?? { network: n.network, model: n.model, connected: n.connected };

  const optChange = opts && optDraft ? optionsChange(opts, optDraft) : {};
  const renamed = opts !== null && optDraft !== null && optDraft.name.trim() !== opts.name;
  const notesChanged = opts !== null && optDraft !== null && optDraft.notes !== opts.notes;
  const optionsDirty = renamed || notesChanged || Object.keys(optChange).length > 0;
  const invalid =
    (hw !== null && !isValidCpu(cpu)) ||
    (optDraft !== null && (!optDraft.boot.some((d) => d.enabled) || !optDraft.name.trim()));
  const cpuChanged = hw !== null && (cpu.vcpus !== hw.vcpus || cpu.threads !== hw.threads);
  const dirty =
    optionsDirty ||
    (hw !== null &&
      (memory !== hw.memory_mib ||
        cpuChanged ||
        hw.nics.some((n) => {
          const e = nicEdits[n.mac];
          return (
            e && (e.network !== n.network || e.model !== n.model || e.connected !== n.connected)
          );
        })));

  const apply = async (confirmed = false, close = false): Promise<boolean> => {
    if (!hw) return false;
    if (opts && optDraft && risky(opts, optDraft) && !confirmed) {
      setConfirmRisky({ close });
      return false;
    }
    setBusy(true);
    let restart = false;
    try {
      if (memory !== hw.memory_mib || cpuChanged) {
        restart = (await api.setCpuMemory(vm.uuid, memory, cpu)).restart_required || restart;
      }
      for (const nic of hw.nics) {
        const e = nicEdits[nic.mac];
        if (!e) continue;
        const change: NicChange = {};
        if (e.network !== nic.network && e.network) change.network = e.network;
        if (e.model !== nic.model) change.model = e.model as NicChange["model"];
        if (e.connected !== nic.connected) change.connected = e.connected;
        if (Object.keys(change).length) {
          restart = (await api.changeNic(vm.uuid, nic.mac, change)).restart_required || restart;
        }
      }
      if (opts && optDraft) {
        if (Object.keys(optChange).length) {
          const result = await api.setOptions(vm.uuid, { ...optChange, confirmed });
          restart = result.restart_required || restart;
        }
        if (renamed) await api.rename(vm.uuid, optDraft.name.trim());
        if (notesChanged) await api.setNotes(vm.uuid, optDraft.notes);
      }
      if (restart) notify(t("settings.saved"), t("settings.nextBoot"));
      await reload();
      return true;
    } catch (err) {
      notifyError(t("settings.applyFailed", { name: vm.name }), err);
      await reload();
      return false;
    } finally {
      setBusy(false);
    }
  };

  const run = async (action: () => Promise<{ restart_required?: boolean } | unknown>) => {
    setBusy(true);
    try {
      const result = (await action()) as { restart_required?: boolean } | undefined;
      if (result?.restart_required) notify(t("settings.saved"), t("settings.nextBoot"));
    } catch (err) {
      notifyError(t("settings.applyFailed", { name: vm.name }), err);
    } finally {
      setBusy(false);
      await reload();
    }
  };

  const defaultNetwork = networks.find((n) => n.name === "kvmnet8")?.name ?? networks[0]?.name;
  const rows: { sel: Selection; icon: typeof Cpu; label: string; summary: string }[] = hw
    ? [
        {
          sel: { kind: "memory" },
          icon: MemoryStick,
          label: t("summary.memory"),
          summary: formatMemory(memory),
        },
        {
          sel: { kind: "cpu" },
          icon: Cpu,
          label: t("summary.processors"),
          summary: cpuText(cpu.vcpus, cpu.threads),
        },
        ...hw.disks.map((d) => ({
          sel: { kind: "disk" as const, target: d.target },
          icon: HardDrive,
          label: t("settings.disk", { bus: d.bus.toUpperCase(), target: d.target }),
          summary: fileName(d.path) ?? "",
        })),
        ...hw.cdroms.map((d) => ({
          sel: { kind: "cdrom" as const, target: d.target },
          icon: Disc3,
          label: t("settings.cdrom", { target: d.target }),
          summary: fileName(d.path) ?? t("menu.noMedia"),
        })),
        ...hw.nics.map((n, i) => ({
          sel: { kind: "nic" as const, mac: n.mac },
          icon: NetworkIcon,
          label: t("settings.nic", { index: i + 1 }),
          summary: `${nicOf(n).network ?? "-"}${nicOf(n).connected ? "" : ` (${t("settings.unplugged")})`}`,
        })),
        ...given.folders.map((f) => ({
          sel: { kind: "folder" as const, name: f.name },
          icon: FolderSymlink,
          label: t("folders.title"),
          summary: f.name,
        })),
        ...given.pci.map((d) => ({
          sel: { kind: "pci" as const, address: d.address },
          icon: CircuitBoard,
          label: t("pci.title"),
          summary: d.name,
        })),
      ]
    : [];
  const same = (a: Selection, b: Selection) => JSON.stringify(a) === JSON.stringify(b);
  const removable =
    selection.kind === "cdrom" ||
    selection.kind === "nic" ||
    selection.kind === "disk" ||
    ((selection.kind === "folder" || selection.kind === "pci") && hw?.active === false);
  const folder =
    selection.kind === "folder" ? given.folders.find((f) => f.name === selection.name) : undefined;
  const pci =
    selection.kind === "pci" ? given.pci.find((d) => d.address === selection.address) : undefined;

  const nic = selection.kind === "nic" ? hw?.nics.find((n) => n.mac === selection.mac) : undefined;
  const cdrom =
    selection.kind === "cdrom" ? hw?.cdroms.find((d) => d.target === selection.target) : undefined;
  const disk =
    selection.kind === "disk" ? hw?.disks.find((d) => d.target === selection.target) : undefined;

  return (
    <>
      <Dialog
        open
        width={760}
        onOpenChange={(open) => !open && onClose()}
        title={t("settings.title", { name: vm.name })}
        buttons={
          <>
            <button
              type="button"
              className="button button-primary"
              disabled={busy || invalid}
              onClick={() =>
                void (dirty ? apply(false, true) : Promise.resolve(true)).then(
                  (ok) => ok && onClose(),
                )
              }
            >
              {t("common.ok")}
            </button>
            <button type="button" className="button" onClick={onClose}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="button"
              disabled={!dirty || busy || invalid}
              onClick={() => void apply()}
            >
              {t("common.apply")}
            </button>
          </>
        }
      >
        <div className="settings-tabs" role="tablist">
          {(["hardware", "options"] as const).map((id) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              className="settings-tab"
              onClick={() => setTab(id)}
            >
              {t(`settings.tab.${id}`)}
            </button>
          ))}
        </div>
        {tab === "options" && opts && optDraft && (
          <OptionsTab options={opts} draft={optDraft} onChange={setOptDraft} />
        )}
        <div className="settings" hidden={tab !== "hardware"}>
          <div className="settings-left">
            <div className="list settings-devices">
              <div className="settings-device settings-device-header" aria-hidden>
                <span>{t("settings.device")}</span>
                <span>{t("settings.summary")}</span>
              </div>
              <ul role="listbox" aria-label={t("settings.device")}>
                {rows.map((row) => (
                  <li
                    key={JSON.stringify(row.sel)}
                    role="option"
                    aria-selected={same(row.sel, selection)}
                    className="list-row settings-device"
                    onClick={() => setSelection(row.sel)}
                  >
                    <span className="settings-device-name">
                      <row.icon aria-hidden />
                      {row.label}
                    </span>
                    <span className="muted">{row.summary}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="settings-left-buttons">
              <DropdownMenu.Root>
                <DropdownMenu.Trigger className="button" disabled={busy || !hw}>
                  {t("settings.add")}
                </DropdownMenu.Trigger>
                <DropdownMenu.Portal>
                  <DropdownMenu.Content className="menu" align="start" sideOffset={2}>
                    <DropdownMenu.Item className="menu-item" onSelect={() => setAddingDisk(true)}>
                      <span className="menu-indicator" />
                      <span className="menu-label">{t("settings.addDisk")}</span>
                    </DropdownMenu.Item>
                    <DropdownMenu.Item
                      className="menu-item"
                      disabled={!defaultNetwork}
                      onSelect={() =>
                        defaultNetwork &&
                        void run(() => api.addNic(vm.uuid, defaultNetwork, "virtio"))
                      }
                    >
                      <span className="menu-indicator" />
                      <span className="menu-label">{t("settings.addNic")}</span>
                    </DropdownMenu.Item>
                    <DropdownMenu.Item
                      className="menu-item"
                      onSelect={() => void run(() => api.addCdrom(vm.uuid, null))}
                    >
                      <span className="menu-indicator" />
                      <span className="menu-label">{t("settings.addCdrom")}</span>
                    </DropdownMenu.Item>
                    {mine && features().shared_folders && (
                      <DropdownMenu.Item
                        className="menu-item"
                        disabled={hw?.active}
                        onSelect={() => setAdding("folder")}
                      >
                        <span className="menu-indicator" />
                        <span className="menu-label">{t("folders.title")}</span>
                      </DropdownMenu.Item>
                    )}
                    {mine && features().pci && (
                      <DropdownMenu.Item
                        className="menu-item"
                        disabled={hw?.active}
                        onSelect={() => setAdding("pci")}
                      >
                        <span className="menu-indicator" />
                        <span className="menu-label">{t("pci.title")}</span>
                      </DropdownMenu.Item>
                    )}
                  </DropdownMenu.Content>
                </DropdownMenu.Portal>
              </DropdownMenu.Root>
              <button
                type="button"
                className="button"
                disabled={busy || !removable}
                onClick={() => setRemoving(selection)}
              >
                {t("settings.remove")}
              </button>
            </div>
          </div>

          <div className="settings-panel">
            {hw?.active && (
              <p className="note note-warn">
                <TriangleAlert aria-hidden />
                <span>{t("settings.runningNote")}</span>
              </p>
            )}
            {hw && selection.kind === "memory" && (
              <fieldset className="group">
                <legend>{t("summary.memory")}</legend>
                <p>{t("settings.memoryIntro")}</p>
                <MemoryField
                  value={memory}
                  onChange={setMemory}
                  hostMib={host?.memory_mib}
                  label={t("settings.memoryLabel")}
                />
                {host && (
                  <p className="muted">
                    {t("settings.hostMemory", {
                      value: formatMemory(nominalHost(host.memory_mib)),
                    })}
                  </p>
                )}
                {memory % 4 !== 0 && <p className="field-error">{t("settings.memoryMultiple")}</p>}
              </fieldset>
            )}
            {hw && selection.kind === "cpu" && (
              <fieldset className="group">
                <legend>{t("summary.processors")}</legend>
                <CpuField value={cpu} onChange={setCpu} hostThreads={host?.cpus} />
                {host && (
                  <p className="muted">
                    {t(host.cores ? "cpu.host" : "cpu.hostThreads", {
                      cores: host.cores,
                      threads: host.cpus,
                    })}
                  </p>
                )}
              </fieldset>
            )}
            {disk && <DiskPanel key={disk.target} uuid={vm.uuid} disk={disk} />}
            {cdrom && (
              <fieldset className="group">
                <legend>{t("settings.cdrom", { target: cdrom.target })}</legend>
                <p className="mono">{cdrom.path ?? t("menu.noMedia")}</p>
                <div className="settings-row">
                  <button type="button" className="button" onClick={() => setPicking(cdrom.target)}>
                    {t("menu.changeIso")}
                  </button>
                  <button
                    type="button"
                    className="button"
                    disabled={!cdrom.path}
                    onClick={() => void run(() => api.changeMedia(vm.uuid, cdrom.target, null))}
                  >
                    {t("menu.eject")}
                  </button>
                </div>
              </fieldset>
            )}
            {folder && (
              <fieldset className="group">
                <legend>{t("folders.title")}</legend>
                <p className="mono">{folder.path}</p>
                {folder.read_only && <p>{t("folders.onlyRead")}</p>}
                {folder.as_root && (
                  <p className="note note-warn">
                    <TriangleAlert aria-hidden />
                    <span>{t("folders.asRoot")}</span>
                  </p>
                )}
                <p>{t("folders.mount")}</p>
                <pre className="mono settings-command">
                  {`sudo mount -t virtiofs ${folder.name} /mnt`}
                </pre>
                <p>{t("folders.windows")}</p>
                <pre className="mono settings-command">
                  {"sc config VirtioFsSvc start= auto && sc start VirtioFsSvc"}
                </pre>
              </fieldset>
            )}
            {pci && (
              <fieldset className="group">
                <legend>{t("pci.title")}</legend>
                <p>{pci.name}</p>
                <p className="mono">{pci.address}</p>
                <p className="muted">{t("pci.given")}</p>
              </fieldset>
            )}
            {nic && (
              <fieldset className="group">
                <legend>{t("settings.nicTitle")}</legend>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={nicOf(nic).connected}
                    onChange={(e) =>
                      setNicEdits({
                        ...nicEdits,
                        [nic.mac]: { ...nicOf(nic), connected: e.target.checked },
                      })
                    }
                  />
                  {t("settings.connected")}
                </label>
                <label className="settings-inline">
                  {t("settings.network")}
                  <select
                    value={nicOf(nic).network ?? ""}
                    onChange={(e) =>
                      setNicEdits({
                        ...nicEdits,
                        [nic.mac]: { ...nicOf(nic), network: e.target.value },
                      })
                    }
                  >
                    {nicOf(nic).network === null && <option value="">-</option>}
                    <NetworkOptions networks={networks} />
                  </select>
                </label>
                <label className="settings-inline">
                  {t("settings.model")}
                  <select
                    value={nicOf(nic).model}
                    onChange={(e) =>
                      setNicEdits({
                        ...nicEdits,
                        [nic.mac]: { ...nicOf(nic), model: e.target.value },
                      })
                    }
                  >
                    {(host?.nic_models ?? ["virtio", "e1000e", "rtl8139", "vmxnet3"]).map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="settings-row">
                  <span className="muted">
                    {t("settings.mac")} <span className="mono">{nic.mac}</span>
                  </span>
                  <button
                    type="button"
                    className="button"
                    disabled={busy || hw?.active}
                    title={hw?.active ? t("errors.vm.not_shut_off") : undefined}
                    onClick={() =>
                      void run(async () => {
                        const { mac } = await api.newMac(vm.uuid, nic.mac);
                        setSelection({ kind: "nic", mac });
                      })
                    }
                  >
                    {t("settings.newMac")}
                  </button>
                </div>
                {nic.target && (
                  <p className="muted">
                    {t("settings.hostInterface")} <span className="mono">{nic.target}</span>
                  </p>
                )}
              </fieldset>
            )}
          </div>
        </div>
      </Dialog>
      {picking && (
        <IsoPicker
          scope={vm.uuid}
          title={t("iso.titleFor", { name: vm.name, target: picking })}
          onPick={(path) => {
            const target = picking;
            setPicking(null);
            void run(() => api.changeMedia(vm.uuid, target, path));
          }}
          onClose={() => setPicking(null)}
        />
      )}
      {confirmRisky && (
        <ConfirmDialog
          title={t("options.riskyTitle")}
          message={t("options.riskyConfirm", { name: vm.name })}
          confirmLabel={t("options.riskyApply")}
          danger
          onCancel={() => setConfirmRisky(null)}
          onConfirm={() => {
            const { close } = confirmRisky;
            setConfirmRisky(null);
            void apply(true).then((ok) => ok && close && onClose());
          }}
        />
      )}
      {addingDisk && (
        <AddDiskDialog
          uuid={vm.uuid}
          off={!hw?.active}
          onCancel={() => setAddingDisk(false)}
          onAdd={(disk) => {
            setAddingDisk(false);
            void run(async () => {
              const added = await api.addDisk(vm.uuid, { ...disk, format: "qcow2" });
              setSelection({ kind: "disk", target: added.target });
            });
          }}
        />
      )}
      {adding === "folder" && (
        <AddFolderDialog
          uuid={vm.uuid}
          onCancel={() => setAdding(null)}
          onAdded={(name) => {
            setAdding(null);
            void reload().then(() => setSelection({ kind: "folder", name }));
          }}
        />
      )}
      {adding === "pci" && (
        <AddPciDialog
          uuid={vm.uuid}
          onCancel={() => setAdding(null)}
          onAdded={() => {
            setAdding(null);
            void reload();
          }}
        />
      )}
      {removing?.kind === "disk" && (
        <RemoveDiskDialog
          uuid={vm.uuid}
          target={removing.target}
          onCancel={() => setRemoving(null)}
          onRemove={(deleteFile) => {
            const { target } = removing;
            setRemoving(null);
            setSelection({ kind: "memory" });
            void run(() => api.removeDisk(vm.uuid, target, deleteFile));
          }}
        />
      )}
      {removing && removing.kind !== "disk" && (
        <ConfirmDialog
          title={t("settings.remove")}
          message={t(CONFIRM[removing.kind as keyof typeof CONFIRM])}
          confirmLabel={t("settings.remove")}
          danger
          onCancel={() => setRemoving(null)}
          onConfirm={() => {
            const target = removing;
            setRemoving(null);
            setSelection({ kind: "memory" });
            void run(() => {
              if (target.kind === "nic") return api.removeNic(vm.uuid, target.mac);
              if (target.kind === "folder") return api.unshareFolder(vm.uuid, target.name);
              if (target.kind === "pci") return api.removePci(vm.uuid, target.address);
              return api.removeCdrom(vm.uuid, (target as { target: string }).target);
            });
          }}
        />
      )}
    </>
  );
}
