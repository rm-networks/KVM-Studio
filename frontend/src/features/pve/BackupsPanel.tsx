import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type ApiError,
  api,
  type PveBackup,
  type PveBackupJob,
  type PveBackups,
  type PveServer,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { formatSize } from "../../i18n/units";
import { type BackupMode, MODES } from "./backups";
import { usePve } from "./pveContext";
import { asError, diskStorages, useNode } from "./useNode";

interface Shown {
  server: PveServer;
  node: string;
}

/** The jobs of the server and the backups its storages hold. */
export function BackupsPanel({ server, node }: Shown) {
  const { t, i18n } = useTranslation();
  const pve = usePve();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const [found, setFound] = useState<PveBackups | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [creating, setCreating] = useState(false);
  const [restoring, setRestoring] = useState<PveBackup | null>(null);
  const [removing, setRemoving] = useState<PveBackup | PveBackupJob | null>(null);
  const load = useCallback(
    () =>
      api.pveBackups(server.id, node).then(
        (all) => {
          setFound(all);
          setError(null);
        },
        (err: unknown) => setError(asError(err)),
      ),
    [server.id, node],
  );
  useEffect(() => void load(), [load]);

  if (!found) return error ? <ErrorMessage error={error} /> : <p>{t("library.loading")}</p>;
  const names = new Map(pve?.vms.get(server.id)?.map((vm) => [vm.vmid, vm.name]));
  const nameOf = (vmid: number) => (names.has(vmid) ? `${names.get(vmid)} (${vmid})` : `${vmid}`);
  const when = (seconds: number) =>
    new Date(seconds * 1000).toLocaleString(i18n.language, {
      dateStyle: "short",
      timeStyle: "short",
    });
  const run = (job: PveBackupJob) =>
    api.pveRunBackupJob(server.id, job.id).then(
      (task) =>
        track(
          task,
          t("serverBackups.jobTask", { job: job.id }),
          t("serverBackups.jobDone", { job: job.id }),
          () => void load(),
        ),
      (err: unknown) => notifyError(t("serverBackups.run"), err),
    );
  return (
    <>
      {error && <ErrorMessage error={error} />}
      <section className="usage">
        <h2 className="usage-title">{t("serverBackups.jobs")}</h2>
        <table className="table">
          <tbody>
            {found.jobs.map((job) => (
              <tr key={job.id}>
                <td>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={job.enabled}
                      onChange={(e) =>
                        void api
                          .pveEnableBackupJob(server.id, job.id, e.target.checked)
                          .then(load, (err: unknown) => notifyError(job.id, err))
                      }
                    />
                    {job.schedule}
                  </label>
                </td>
                <td>{job.vmids?.map(nameOf).join(", ") ?? (job.pool || t("serverBackups.all"))}</td>
                <td>{job.storage}</td>
                <td className="muted">
                  {job.enabled &&
                    job.next !== null &&
                    t("serverBackups.next", { when: when(job.next) })}
                </td>
                <td>
                  <div className="server-buttons">
                    <button type="button" className="button" onClick={() => void run(job)}>
                      {t("serverBackups.run")}
                    </button>
                    <button type="button" className="button" onClick={() => setRemoving(job)}>
                      {t("esxi.delete")}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {found.jobs.length === 0 && (
              <tr>
                <td className="muted">{t("serverBackups.noJob")}</td>
              </tr>
            )}
          </tbody>
        </table>
        <button
          type="button"
          className="button"
          disabled={found.storages.length === 0}
          onClick={() => setCreating(true)}
        >
          {t("serverBackups.newJob")}
        </button>
      </section>
      <section className="usage">
        <h2 className="usage-title">{t("serverBackups.held")}</h2>
        <table className="table">
          <thead>
            <tr>
              <th>{t("pve.vm")}</th>
              <th>{t("serverBackups.date")}</th>
              <th>{t("pve.storage")}</th>
              <th>{t("serverBackups.size")}</th>
              <th>{t("serverBackups.notes")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {found.backups.map((b) => (
              <tr key={b.volume}>
                <td title={b.volume}>{b.vmid !== null && nameOf(b.vmid)}</td>
                <td>{when(b.created)}</td>
                <td>{b.storage}</td>
                <td>{formatSize(b.size)}</td>
                <td className="muted">{b.notes}</td>
                <td>
                  <div className="server-buttons">
                    {b.vm && (
                      <button type="button" className="button" onClick={() => setRestoring(b)}>
                        {t("serverBackups.restore")}
                      </button>
                    )}
                    <button
                      type="button"
                      className="button"
                      disabled={b.protected}
                      title={b.protected ? t("serverBackups.protected") : undefined}
                      onClick={() => setRemoving(b)}
                    >
                      {t("esxi.delete")}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {found.backups.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">
                  {t(found.storages.length ? "serverBackups.none" : "serverBackups.noStorage")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
      {creating && (
        <JobDialog
          server={server}
          storages={found.storages}
          onDone={() => {
            setCreating(false);
            void load();
          }}
          onClose={() => setCreating(false)}
        />
      )}
      {restoring && (
        <RestoreDialog
          server={server}
          node={node}
          backup={restoring}
          onClose={() => setRestoring(null)}
        />
      )}
      {removing && (
        <ConfirmDialog
          title={t("volume" in removing ? "serverBackups.delete" : "serverBackups.deleteJob")}
          confirmLabel={t("esxi.delete")}
          onConfirm={() =>
            ("volume" in removing
              ? api.pveDeleteBackup(server.id, node, removing.volume)
              : api.pveDeleteBackupJob(server.id, removing.id)
            ).then(load)
          }
          onClose={() => setRemoving(null)}
        >
          <p>
            {"volume" in removing
              ? t("serverBackups.deleteConfirm", { name: removing.volume })
              : t("serverBackups.deleteJobConfirm", { name: removing.schedule })}
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}

function RestoreDialog({
  server,
  node,
  backup,
  onClose,
}: Shown & { backup: PveBackup; onClose: () => void }) {
  const { t } = useTranslation();
  const pve = usePve();
  const { track } = useTasks();
  const vm = pve?.vms.get(server.id)?.find((v) => v.vmid === backup.vmid);
  const storages = diskStorages(useNode(server.id).resources);
  const [storage, setStorage] = useState("");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const submit = () => {
    setBusy(true);
    api
      .pveRestore(server.id, node, {
        volume: backup.volume,
        storage: storage || null,
        over: over && vm ? vm.vmid : null,
      })
      .then(
        (task) => {
          const name = vm?.name ?? `${backup.vmid ?? backup.volume}`;
          track(
            task,
            t("serverBackups.restoreTask", { name }),
            t("serverBackups.restoreDone", { name }),
            () => pve?.refresh(),
          );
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
      onOpenChange={(open) => !open && onClose()}
      title={t("serverBackups.restoreTitle")}
      buttons={
        <>
          <button
            type="button"
            className={over ? "button button-danger" : "button button-primary"}
            disabled={busy}
            onClick={submit}
          >
            {t(over ? "serverBackups.replace" : "serverBackups.restoreButton")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      <p className="mono">{backup.volume}</p>
      <label className="check">
        <input type="radio" checked={!over} onChange={() => setOver(false)} />
        {t("serverBackups.asNew")}
      </label>
      {vm && (
        <label className="check">
          <input
            type="radio"
            checked={over}
            disabled={vm.state !== "shutoff"}
            onChange={() => setOver(true)}
          />
          {t(vm.state === "shutoff" ? "serverBackups.over" : "serverBackups.overOn", {
            name: vm.name,
          })}
        </label>
      )}
      <div className="form">
        <label htmlFor="restore-storage">{t("pve.storage")}</label>
        <select id="restore-storage" value={storage} onChange={(e) => setStorage(e.target.value)}>
          <option value="">{t("serverBackups.sameStorage")}</option>
          {storages.map((s) => (
            <option key={s.name} value={s.name}>
              {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
            </option>
          ))}
        </select>
      </div>
      {over && <p className="note note-warn">{t("serverBackups.overHint")}</p>}
    </Dialog>
  );
}

function JobDialog({
  server,
  storages,
  onDone,
  onClose,
}: {
  server: PveServer;
  storages: string[];
  onDone: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const vms = usePve()?.vms.get(server.id) ?? [];
  const [schedule, setSchedule] = useState("02:00");
  const [storage, setStorage] = useState(storages[0] ?? "");
  const [mode, setMode] = useState<BackupMode>("snapshot");
  const [keep, setKeep] = useState("");
  const [picked, setPicked] = useState<ReadonlySet<number> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const submit = () => {
    setBusy(true);
    api
      .pveCreateBackupJob(server.id, {
        schedule: schedule.trim(),
        storage,
        mode,
        vmids: picked ? [...picked] : null,
        keep: keep ? Number(keep) : null,
        comment: "",
      })
      .then(onDone, (err: unknown) => {
        setBusy(false);
        setError(asError(err));
      });
  };
  const toggle = (vmid: number) => {
    const next = new Set(picked);
    if (!next.delete(vmid)) next.add(vmid);
    setPicked(next);
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("serverBackups.newJob").replace("…", "")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !schedule.trim() || !storage || picked?.size === 0}
            onClick={submit}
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
      <div className="form">
        <label htmlFor="job-schedule">{t("serverBackups.schedule")}</label>
        <input
          id="job-schedule"
          type="text"
          value={schedule}
          onChange={(e) => setSchedule(e.target.value)}
        />
        <label htmlFor="job-storage">{t("pve.storage")}</label>
        <select id="job-storage" value={storage} onChange={(e) => setStorage(e.target.value)}>
          {storages.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <label htmlFor="job-mode">{t("serverBackups.mode")}</label>
        <select id="job-mode" value={mode} onChange={(e) => setMode(e.target.value as BackupMode)}>
          {MODES.map((m) => (
            <option key={m} value={m}>
              {t(`serverBackups.modes.${m}`)}
            </option>
          ))}
        </select>
        <label htmlFor="job-keep">{t("serverBackups.keep")}</label>
        <input
          id="job-keep"
          type="number"
          min={1}
          placeholder={t("serverBackups.keepAll")}
          value={keep}
          onChange={(e) => setKeep(e.target.value)}
        />
      </div>
      <p className="muted">{t("serverBackups.scheduleHint")}</p>
      <label className="check">
        <input
          type="checkbox"
          checked={picked === null}
          onChange={(e) => setPicked(e.target.checked ? null : new Set())}
        />
        {t("serverBackups.allVms")}
      </label>
      {picked &&
        vms.map((vm) => (
          <label key={vm.vmid} className="check">
            <input type="checkbox" checked={picked.has(vm.vmid)} onChange={() => toggle(vm.vmid)} />
            {`${vm.name} (${vm.vmid})`}
          </label>
        ))}
    </Dialog>
  );
}
