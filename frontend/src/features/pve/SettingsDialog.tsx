import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Cpu, Disc, HardDrive, type Icon, Memory, Network } from "../../icons";
import {
  type ApiError,
  api,
  isEsxiId,
  isManagedId,
  type PveDrive,
  type PveHardware,
  type PveNic,
  type PveNode,
} from "../../api/client";
import { formatMemory } from "../../i18n/units";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { MemoryField } from "../../components/MemoryField";
import { useTasks } from "../../components/taskContext";
import { openLink } from "../../platform/links";
import { AddRemoteDisk, RemoveRemoteDrive } from "./DriveDialogs";
import { CpuTypeField } from "./CpuTypeField";
import { MoveDisk } from "./MoveDisk";
import { NicFields } from "./NicFields";
import { type RemoteVm, webAddress } from "./pveContext";
import { type Values, changeOf, draftOf } from "./remoteDraft";
import { DISPLAYS, asError, diskStorages, isEsxiName, isRemoteName } from "./useNode";
import "../vm-settings/VmSettings.css";

interface Props {
  remote: RemoteVm;
  onSaved: () => void;
  onClose: () => void;
}

const DRIVE_ICONS: Partial<Record<PveDrive["kind"], Icon>> = { cdrom: Disc };

/** A Datacenter Manager changes neither the disks nor the network cards of a VM. */
const read = (server: string, vmid: number) =>
  api
    .pveHardware(server, vmid)
    .then((hw) => (isManagedId(server) ? { ...hw, drives: [], nics: [] } : hw));

/** Devices and options of a remote VM, laid out as for a VM of this computer. */
export function SettingsDialog({ remote, onSaved, onClose }: Props) {
  const { t } = useTranslation();
  const { server, vm } = remote;
  const esxi = isEsxiId(server.id);
  const managed = isManagedId(server.id);
  const [hw, setHw] = useState<PveHardware | null>(null);
  const [node, setNode] = useState<PveNode | null>(null);
  const [draft, setDraft] = useState<Values | null>(null);
  const [nics, setNics] = useState<Record<string, PveNic>>({});
  const [selected, setSelected] = useState("memory");
  const [tab, setTab] = useState<"hardware" | "options">("hardware");
  const [dialog, setDialog] = useState<"disk" | "remove" | null>(null);
  const [grow, setGrow] = useState(0);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const { track } = useTasks();
  const load = useCallback(
    () => read(server.id, vm.vmid).then((found) => (setHw(found), found)),
    [server.id, vm.vmid],
  );
  useEffect(() => {
    let gone = false;
    read(server.id, vm.vmid).then(
      (found) => {
        if (gone) return;
        setHw(found);
        setDraft(draftOf(found, vm.name));
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    api.pveNode(server.id, vm.node).then(
      (found) => !gone && setNode(found),
      () => undefined,
    );
    return () => {
      gone = true;
    };
  }, [server.id, vm.vmid, vm.node, vm.name]);

  /** A device changes at once; what is typed elsewhere in the dialog stays. */
  const run = (work: (digest: string) => Promise<unknown>, then?: string) => {
    if (!hw) return;
    setBusy(true);
    setError(null);
    work(hw.digest)
      .then(
        () => then && setSelected(then),
        (err: unknown) => setError(asError(err)),
      )
      .then(load)
      .catch((err: unknown) => setError(asError(err)))
      .finally(() => setBusy(false));
  };

  const before = hw && draftOf(hw, vm.name);
  const change = before && draft ? changeOf(before, draft) : {};
  const nicChanges = (hw?.nics ?? []).flatMap((n) => {
    const edit = nics[n.key];
    return edit && JSON.stringify(edit) !== JSON.stringify(n) ? [edit] : [];
  });
  const valid =
    draft !== null &&
    (esxi ? isEsxiName(draft.name) : isRemoteName(draft.name)) &&
    draft.cores >= 1 &&
    draft.sockets >= 1 &&
    draft.memory_mib >= 16;

  const submit = async () => {
    if (!hw) return;
    setBusy(true);
    setError(null);
    try {
      let { digest } = hw;
      if (Object.keys(change).length) {
        await api.pveChange(server.id, vm.vmid, { digest, ...change });
        digest = (await load()).digest;
      }
      for (const nic of nicChanges) {
        await api.pveChangeNic(server.id, vm.vmid, nic.key, {
          digest,
          model: nic.model as never,
          bridge: nic.bridge,
          vlan: nic.vlan,
          firewall: nic.firewall,
          connected: nic.connected,
        });
        digest = (await load()).digest;
      }
      onSaved();
    } catch (err) {
      setError(asError(err));
      setBusy(false);
    }
  };

  const set = (values: Partial<Values>) => draft && setDraft({ ...draft, ...values });
  const check = (key: "agent" | "autostart" | "protection") => (
    <label className="check">
      <input
        type="checkbox"
        checked={draft?.[key] ?? false}
        onChange={(e) => set({ [key]: e.target.checked })}
      />
      {t(`pve.option.${key}`)}
    </label>
  );
  const driveName = (d: PveDrive) =>
    d.kind === "disk" ? t("pve.disk", { key: d.key }) : t(`pve.drive.${d.kind}`, { key: d.key });
  const rows =
    hw && draft
      ? [
          {
            id: "memory",
            icon: Memory,
            label: t("summary.memory"),
            summary: formatMemory(draft.memory_mib),
          },
          {
            id: "cpu",
            icon: Cpu,
            label: t("summary.processors"),
            summary: t("cpu.coresOnly", { count: draft.sockets * draft.cores }),
          },
          ...hw.drives.map((d) => ({
            id: d.key,
            icon: DRIVE_ICONS[d.kind] ?? HardDrive,
            label: driveName(d),
            summary:
              d.kind === "cdrom"
                ? d.volume.split("/").pop() || t("menu.noMedia")
                : d.size || d.volume,
          })),
          ...hw.nics.map((n) => ({
            id: n.key,
            icon: Network,
            label: t("pve.networkCard", { index: Number(n.key.slice(3)) }),
            summary: (nics[n.key] ?? n).bridge || t("pve.noNetwork"),
          })),
        ]
      : [];
  const drive = hw?.drives.find((d) => d.key === selected);
  const nic = hw?.nics.find((n) => n.key === selected);
  const gib = drive ? parseFloat(drive.size) * (drive.size.endsWith("T") ? 1024 : 1) : 0;
  const bootable = hw
    ? [
        ...hw.drives.filter((d) => d.kind === "disk" || d.kind === "cdrom").map((d) => d.key),
        ...hw.nics.map((n) => n.key),
      ]
    : [];
  const boot = draft?.boot ?? [];
  const move = (key: string, by: number) => {
    const next = boot.filter((k) => k !== key);
    next.splice(boot.indexOf(key) + by, 0, key);
    set({ boot: next });
  };

  return (
    <>
      <Dialog
        open
        width={760}
        onOpenChange={(open) => !open && onClose()}
        title={t("pve.settingsTitle", { name: vm.name })}
        extraButtons={
          <button
            type="button"
            className="button"
            onClick={() => openLink(webAddress(server, vm.vmid))}
          >
            {t("pve.openWeb")}
          </button>
        }
        buttons={
          <>
            <button
              type="button"
              className="button button-primary"
              disabled={!valid || busy}
              onClick={() => void submit()}
            >
              {t("common.ok")}
            </button>
            <button type="button" className="button" onClick={onClose}>
              {t("common.cancel")}
            </button>
          </>
        }
      >
        {error && <ErrorMessage error={error} />}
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
        <div className="settings" hidden={tab !== "hardware"}>
          <div className="settings-left">
            <div className="list settings-devices">
              <ul role="listbox" aria-label={t("settings.device")}>
                {rows.map((row) => (
                  <li
                    key={row.id}
                    role="option"
                    aria-selected={row.id === selected}
                    className="list-row settings-device"
                    onClick={() => {
                      setSelected(row.id);
                      setGrow(0);
                    }}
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
            {managed && <p className="muted">{t("pdm.hardwareHint")}</p>}
            <div className="settings-left-buttons" hidden={managed}>
              <DropdownMenu.Root>
                <DropdownMenu.Trigger className="button" disabled={busy || !hw || !node}>
                  {t("settings.add")}
                </DropdownMenu.Trigger>
                <DropdownMenu.Portal>
                  <DropdownMenu.Content className="menu" align="start" sideOffset={2}>
                    {(
                      [
                        ["addDisk", () => setDialog("disk")],
                        [
                          "addNic",
                          () =>
                            run((digest) =>
                              api.pveAddNic(server.id, vm.vmid, {
                                digest,
                                model: esxi ? "vmxnet3" : "virtio",
                                bridge: node?.bridges[0] ?? "",
                                vlan: null,
                                firewall: false,
                                connected: true,
                              }),
                            ),
                        ],
                        [
                          "addCdrom",
                          () => run((digest) => api.pveAddCdrom(server.id, vm.vmid, digest, null)),
                        ],
                      ] as const
                    ).map(([key, act]) => (
                      <DropdownMenu.Item key={key} className="menu-item" onSelect={act}>
                        <span className="menu-indicator" />
                        <span className="menu-label">{t(`settings.${key}`)}</span>
                      </DropdownMenu.Item>
                    ))}
                  </DropdownMenu.Content>
                </DropdownMenu.Portal>
              </DropdownMenu.Root>
              <button
                type="button"
                className="button"
                disabled={busy || !(drive || nic)}
                onClick={() => setDialog("remove")}
              >
                {t("settings.remove")}
              </button>
            </div>
          </div>
          <div className="settings-panel">
            {vm.state !== "shutoff" && <p className="muted">{t("pve.liveNote")}</p>}
            {hw && hw.pending.length > 0 && (
              <p className="note note-warn">{t("pve.waiting", { what: hw.pending.join(", ") })}</p>
            )}
            {draft && selected === "memory" && (
              <fieldset className="group">
                <legend>{t("summary.memory")}</legend>
                <MemoryField
                  value={draft.memory_mib}
                  onChange={(memory_mib) => set({ memory_mib })}
                  hostMib={node?.memory_mib}
                  label={t("summary.memory")}
                />
              </fieldset>
            )}
            {draft && selected === "cpu" && (
              <fieldset className="group">
                <legend>{t("summary.processors")}</legend>
                <div className="form">
                  {(["sockets", "cores"] as const).map((key) => (
                    <label key={key} style={{ display: "contents" }}>
                      <span>{t(`pve.${key}`)}</span>
                      <input
                        type="number"
                        min={1}
                        value={draft[key] || ""}
                        onChange={(e) => set({ [key]: Number(e.target.value) })}
                      />
                    </label>
                  ))}
                  {!esxi && (
                    <>
                      {" "}
                      <label htmlFor="pve-cpu">{t("pve.cpuType")}</label>
                      <CpuTypeField
                        id="pve-cpu"
                        value={draft.cpu}
                        models={node?.cpu_models ?? []}
                        onChange={(cpu) => set({ cpu })}
                      />
                    </>
                  )}
                </div>
              </fieldset>
            )}
            {drive && (
              <fieldset className="group">
                <legend>{driveName(drive)}</legend>
                <p className="mono">{drive.volume || t("menu.noMedia")}</p>
                {drive.kind === "cdrom" && (
                  <select
                    aria-label={t("pve.iso")}
                    value={drive.volume}
                    disabled={busy || !node}
                    onChange={(e) =>
                      run((digest) =>
                        api.pveSetMedia(
                          server.id,
                          vm.vmid,
                          drive.key,
                          digest,
                          e.target.value || null,
                        ),
                      )
                    }
                  >
                    <option value="">{t("menu.noMedia")}</option>
                    {[...new Set([drive.volume, ...(node?.isos ?? [])])]
                      .filter(Boolean)
                      .map((v) => (
                        <option key={v} value={v}>
                          {v.split("/").pop()}
                        </option>
                      ))}
                  </select>
                )}
                {drive.kind === "disk" && (
                  <label className="settings-inline">
                    {t("pve.newSize")}
                    <input
                      type="number"
                      min={Math.ceil(gib)}
                      value={grow || Math.ceil(gib) || ""}
                      onChange={(e) => setGrow(Number(e.target.value))}
                    />
                    <button
                      type="button"
                      className="button"
                      disabled={busy || grow <= gib}
                      onClick={() =>
                        run((digest) =>
                          api.pveResizeDisk(server.id, vm.vmid, drive.key, digest, grow),
                        )
                      }
                    >
                      {t("pve.grow")}
                    </button>
                  </label>
                )}
                {drive.kind === "disk" && !esxi && (
                  <MoveDisk
                    key={drive.key}
                    volume={drive.volume}
                    storages={diskStorages(node)}
                    busy={busy}
                    onMove={(storage, format) =>
                      run((digest) =>
                        api
                          .pveMoveDisk(server.id, vm.vmid, drive.key, { digest, storage, format })
                          .then((task) =>
                            track(
                              task,
                              t("pve.moveDiskTask", { name: vm.name, storage }),
                              t("pve.moveDiskDone", { name: vm.name, storage }),
                              () => void load().catch(() => undefined),
                            ),
                          ),
                      )
                    }
                  />
                )}
                {drive.kind === "unused" && (
                  <button
                    type="button"
                    className="button"
                    disabled={busy}
                    onClick={() =>
                      run((digest) =>
                        api
                          .pveAttachDisk(server.id, vm.vmid, drive.key, digest, "scsi")
                          .then(({ key }) => setSelected(key)),
                      )
                    }
                  >
                    {t("pve.attach")}
                  </button>
                )}
              </fieldset>
            )}
            {nic && (
              <fieldset className="group">
                <legend>{t("pve.networkCard", { index: Number(nic.key.slice(3)) })}</legend>
                <NicFields
                  nic={nics[nic.key] ?? nic}
                  bridges={node?.bridges ?? []}
                  esxi={esxi}
                  onChange={(values) =>
                    setNics({ ...nics, [nic.key]: { ...(nics[nic.key] ?? nic), ...values } })
                  }
                />
                <p className="muted mono">{nic.mac}</p>
              </fieldset>
            )}
          </div>
        </div>
        {tab === "options" && draft && hw && (
          <div className="settings settings-panel" style={{ display: "block" }}>
            <div className="form">
              <label htmlFor="pve-set-name">{t("pve.name")}</label>
              <input
                id="pve-set-name"
                type="text"
                value={draft.name}
                maxLength={255}
                onChange={(e) => set({ name: e.target.value })}
              />
              {!esxi && (
                <>
                  {" "}
                  <label htmlFor="pve-set-display">{t("pve.display")}</label>
                  <select
                    id="pve-set-display"
                    value={draft.display}
                    onChange={(e) => set({ display: e.target.value })}
                  >
                    {[...new Set([hw.display, ...DISPLAYS])].map((d) => (
                      <option key={d} value={d}>
                        {t(`pve.displays.${d}`, { defaultValue: d })}
                      </option>
                    ))}
                  </select>
                  <p className="muted form-wide">{t("pve.displayHint")}</p>
                  <label htmlFor="pve-set-tags">{t("pve.tags")}</label>
                  <input
                    id="pve-set-tags"
                    type="text"
                    value={draft.tags}
                    onChange={(e) => set({ tags: e.target.value })}
                  />
                </>
              )}
              <span>{t("pve.firmware")}</span>
              <span>
                {hw.uefi ? "UEFI" : "BIOS"}
                {hw.tpm && ", TPM"}
              </span>
            </div>
            {!esxi && (
              <>
                {" "}
                {check("autostart")}
                {check("agent")}
                {check("protection")}
                <fieldset className="group">
                  <legend>{t("pve.bootOrder")}</legend>
                  {[...boot, ...bootable.filter((k) => !boot.includes(k))].map((key) => {
                    const at = boot.indexOf(key);
                    return (
                      <div key={key} className="settings-inline">
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={at >= 0}
                            onChange={(e) =>
                              set({
                                boot: e.target.checked
                                  ? [...boot, key]
                                  : boot.filter((k) => k !== key),
                              })
                            }
                          />
                          {key}
                        </label>
                        <button
                          type="button"
                          className="button"
                          disabled={at < 1}
                          onClick={() => move(key, -1)}
                        >
                          {t("pve.up")}
                        </button>
                        <button
                          type="button"
                          className="button"
                          disabled={at < 0 || at === boot.length - 1}
                          onClick={() => move(key, 1)}
                        >
                          {t("pve.down")}
                        </button>
                      </div>
                    );
                  })}
                </fieldset>
              </>
            )}
            <label className="field">
              <span>{t("pve.notes")}</span>
              <textarea
                rows={3}
                value={draft.notes}
                onChange={(e) => set({ notes: e.target.value })}
              />
            </label>
          </div>
        )}
      </Dialog>
      {dialog === "disk" && node && (
        <AddRemoteDisk
          node={node}
          esxi={esxi}
          onAdd={(body) => {
            setDialog(null);
            run((digest) => api.pveAddDisk(server.id, vm.vmid, { digest, ...body }));
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "remove" && (drive || nic) && (
        <RemoveRemoteDrive
          name={drive ? driveName(drive) : t("pve.networkCard", { index: selected.slice(3) })}
          drive={drive ?? null}
          esxi={esxi}
          onRemove={(erase) => {
            setDialog(null);
            run(
              (digest) =>
                drive
                  ? api.pveRemoveDrive(server.id, vm.vmid, drive.key, digest, erase)
                  : api.pveRemoveNic(server.id, vm.vmid, selected, digest),
              "memory",
            );
          }}
          onClose={() => setDialog(null)}
        />
      )}
    </>
  );
}
