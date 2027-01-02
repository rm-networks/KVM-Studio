import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  ApiError,
  api,
  type HostCapabilities,
  type ImportPlan,
  type ImportRequest,
  type LibraryInfo,
  type Network,
  type ProfileInfo,
} from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { CpuField } from "../../components/CpuField";
import { isValidCpu } from "../../components/cpuShape";
import { MemoryField } from "../../components/MemoryField";
import { useTasks } from "../../components/taskContext";
import { baseName } from "../../platform/paths";
import { formatSize } from "../../i18n/units";
import { NetworkOptions } from "../../components/NetworkOptions";
import { freeName } from "./freeName";
import { isValidName } from "../library/names";
import { useWarnings } from "../pve/useWarnings";
import "./ImportDialog.css";

interface Props {
  path: string;
  library: LibraryInfo | null;
  initialFolder: string;
  /** Names already taken on this computer. */
  taken: string[];
  onImported: (uuid: string, name: string) => void;
  onClose: () => void;
}

const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

/** File > Import: what the file describes, to keep or change, then the copy. */
export function ImportDialog({ path, library, initialFolder, taken, onImported, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const warn = useWarnings();
  const [plan, setPlan] = useState<ImportPlan | null>(null);
  const [host, setHost] = useState<HostCapabilities | null>(null);
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [networks, setNetworks] = useState<Network[]>([]);
  const [draft, setDraft] = useState<Omit<ImportRequest, "path" | "nics"> | null>(null);
  // One network of this computer for each card of the file; "" leaves the card out.
  const [plugs, setPlugs] = useState<string[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    Promise.all([api.importPlan(path), api.host(), api.profiles(), api.networks()]).then(
      ([found, caps, known, nets]) => {
        if (gone) return;
        const wired = nets.find((n) => n.name === "kvmnet8")?.name ?? nets[0]?.name ?? "";
        setPlan(found);
        setHost(caps);
        setProfiles(known);
        setNetworks(nets);
        // A backup goes back to its own networks, where they are still there.
        setPlugs(found.nics.map((c) => nets.find((n) => n.name === c.network)?.name ?? wired));
        setDraft({
          name: freeName(found.name, taken),
          folder: initialFolder,
          profile: found.profile,
          memory_mib: Math.max(64, Math.min(found.memory_mib, caps.memory_mib)),
          ...(found.vcpus <= caps.cpus
            ? { vcpus: found.vcpus, threads: found.threads }
            : { vcpus: caps.cpus, threads: 1 }),
          uefi: found.uefi && caps.uefi,
          secure_boot: found.secure_boot && caps.secure_boot,
          tpm: found.tpm && caps.tpm,
          disk_bus: caps.disk_buses.find((bus) => bus === found.disk_bus) ?? "sata",
        });
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
    // Read once: the names taken only matter for the first proposal.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  const change = (values: Partial<NonNullable<typeof draft>>) =>
    setDraft((d) => (d ? { ...d, ...values } : d));
  const used = draft !== null && taken.includes(draft.name);
  const ready = plan && draft && isValidName(draft.name) && !used && isValidCpu(draft) && !busy;

  const submit = () => {
    if (!plan || !draft) return;
    setBusy(true);
    setError(null);
    const nics = plan.nics.flatMap((nic, i) => {
      const network = plugs[i];
      return network ? [{ network, model: nic.model as "e1000e", mac: nic.mac }] : [];
    });
    const { name } = draft;
    api.importAppliance({ ...draft, path, nics }).then(
      (task) => {
        track(task, t("import.task", { name }), t("import.done", { name }), (end) => {
          if (end.state === "done") onImported(String(end.result.uuid), name);
          warn(name, end);
        });
        onClose();
      },
      (err: unknown) => {
        setBusy(false);
        setError(asError(err));
      },
    );
  };

  return (
    <Dialog
      open
      width={600}
      onOpenChange={(open) => !open && onClose()}
      title={t("import.title", { file: baseName(path) })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready}
            onClick={submit}
          >
            {t("import.confirm")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      {!plan && !error && <p>{t("import.reading")}</p>}
      {plan && draft && (
        <>
          <div className="form">
            <label htmlFor="import-name">{t("wizard.vmName")}</label>
            <input
              id="import-name"
              type="text"
              value={draft.name}
              maxLength={64}
              onChange={(e) => change({ name: e.target.value })}
            />
            {(library?.folders.length ?? 0) > 0 && (
              <>
                <label htmlFor="import-folder">{t("wizard.folder")}</label>
                <select
                  id="import-folder"
                  value={draft.folder}
                  onChange={(e) => change({ folder: e.target.value })}
                >
                  <option value="">{t("library.myComputer")}</option>
                  {library?.folders.map((f) => (
                    <option key={f}>{f}</option>
                  ))}
                </select>
              </>
            )}
            <label htmlFor="import-profile">{t("wizard.step.os")}</label>
            <div>
              <select
                id="import-profile"
                value={draft.profile}
                onChange={(e) => change({ profile: e.target.value })}
              >
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {t(`wizard.profile.${p.id}`)}
                  </option>
                ))}
              </select>
              {plan.system && <p className="muted import-note">{plan.system}</p>}
            </div>
            <span>{t("summary.processors")}</span>
            <CpuField value={draft} onChange={change} hostThreads={host?.cpus} />
            <span>{t("summary.memory")}</span>
            <MemoryField
              label={t("summary.memory")}
              value={draft.memory_mib}
              hostMib={host?.memory_mib}
              onChange={(memory_mib) => change({ memory_mib })}
            />
            <label htmlFor="import-firmware">{t("wizard.firmware")}</label>
            <select
              id="import-firmware"
              value={draft.uefi ? "uefi" : "bios"}
              onChange={(e) =>
                change({
                  uefi: e.target.value === "uefi",
                  secure_boot: e.target.value === "uefi" && draft.secure_boot,
                })
              }
            >
              <option value="bios">BIOS</option>
              {host?.uefi && <option value="uefi">UEFI</option>}
            </select>
            <label htmlFor="import-bus">{t("import.bus")}</label>
            <select
              id="import-bus"
              value={draft.disk_bus}
              onChange={(e) => change({ disk_bus: e.target.value as "sata" })}
            >
              {(host?.disk_buses ?? ["sata"]).map((bus) => (
                <option key={bus} value={bus}>
                  {t(`wizard.bus.${bus}`)}
                </option>
              ))}
            </select>
            <span>{t("import.disks")}</span>
            <ul className="import-list">
              {plan.disks.map((disk) => (
                <li key={disk.name}>
                  {t("import.disk", {
                    name: disk.name,
                    size: formatSize(disk.size),
                    capacity: formatSize(disk.capacity),
                  })}
                </li>
              ))}
            </ul>
            {plan.nics.map((nic, i) => {
              const label = t("import.nic", { n: i + 1 });
              return [
                <label key={`l${i}`} htmlFor={`import-nic-${i}`}>
                  {label}
                </label>,
                <div key={`s${i}`}>
                  <select
                    id={`import-nic-${i}`}
                    value={plugs[i]}
                    onChange={(e) =>
                      setPlugs((all) => all.map((p, at) => (at === i ? e.target.value : p)))
                    }
                  >
                    <NetworkOptions networks={networks} />
                    <option value="">{t("import.noCard")}</option>
                  </select>
                  {nic.network && (
                    <span className="muted import-note">
                      {t("import.was", { network: nic.network })}
                    </span>
                  )}
                  {plan.disk_bus && (
                    <span className="muted import-note">
                      {nic.mac ? t("import.macKept", { mac: nic.mac }) : t("import.macNew")}
                    </span>
                  )}
                </div>,
              ];
            })}
          </div>
          {used && <p className="field-error">{t("errors.vm.exists")}</p>}
          {[...new Set(plan.warnings)].map((code) => (
            <p key={code} className="muted">
              {t(`import.warning.${code}`)}
            </p>
          ))}
          {plan.ignored.length > 0 && (
            <p className="muted">
              {t("import.ignored", { devices: [...new Set(plan.ignored)].join(", ") })}
            </p>
          )}
          {plan.tpm && !draft.tpm && <p className="muted">{t("import.noTpm")}</p>}
          {!plan.warnings.includes("tpm_too_new") && (
            <p className="muted">{t(plan.disk_bus ? "import.backupHint" : "import.hint")}</p>
          )}
        </>
      )}
    </Dialog>
  );
}
