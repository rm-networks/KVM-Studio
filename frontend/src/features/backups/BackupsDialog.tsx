import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  api,
  ApiError,
  type BackupSettings,
  type TaskInfo,
  type VmBackups,
  type VmSummary,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { features } from "../../platform/features";
import { CopyNotes } from "../pve/CopyNotes";
import { BrowseButton } from "../files/BrowseButton";
import { formatSize } from "../../i18n/units";
import "./BackupsDialog.css";

const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

interface Props {
  vm: VmSummary;
  /** Opens the import on this file: a restored VM is a new one. */
  onRestore: (file: string) => void;
  onClose: () => void;
}

/** The backups of a VM: where they go, how often, and those there are. */
export function BackupsDialog({ vm, onRestore, onClose }: Props) {
  const { t, i18n } = useTranslation();
  const { track } = useTasks();
  const [found, setFound] = useState<VmBackups | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => api.backups(vm.uuid).then(setFound, (err: unknown) => setError(asError(err))),
    [vm.uuid],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const run = (work: Promise<unknown>) => {
    setBusy(true);
    setError(null);
    return work
      .catch((err: unknown) => setError(asError(err)))
      .then(load)
      .finally(() => setBusy(false));
  };
  const change = (patch: Partial<BackupSettings>) => {
    if (found) void run(api.setBackups(vm.uuid, { ...found.settings, ...patch } as BackupSettings));
  };
  const follow = (started: Promise<TaskInfo>, label: string, done: string) =>
    run(started.then((task) => track(task, label, done, () => void load())));

  const settings = found?.settings;
  const chosen = found?.backups.find((b) => b.file === selected) ?? null;
  const canRun = vm.state === "shutoff" || features().live_backup;

  return (
    <>
      <Dialog
        open
        width={680}
        onOpenChange={(open) => !open && onClose()}
        title={t("backups.title", { name: vm.name })}
        buttons={
          <button type="button" className="button button-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        }
      >
        {error && <ErrorMessage error={error} />}
        {settings && (
          <fieldset className="group">
            <legend>{t("backups.settings")}</legend>
            <div className="form">
              <span>{t("backups.folder")}</span>
              <div className="backups-folder">
                <span className="mono" title={settings.folder}>
                  {settings.folder || t("backups.noFolder")}
                </span>
                <BrowseButton
                  kind="folder"
                  start={settings.folder || null}
                  title={t("backups.folder")}
                  onPick={(folder) => change({ folder })}
                  disabled={busy}
                />
              </div>
              <label htmlFor="backup-every">{t("backups.every")}</label>
              <select
                id="backup-every"
                value={settings.every ?? ""}
                disabled={busy || !settings.folder}
                onChange={(e) =>
                  change({ every: (e.target.value || null) as BackupSettings["every"] })
                }
              >
                <option value="">{t("backups.manual")}</option>
                <option value="day">{t("snapshots.every.day")}</option>
                <option value="week">{t("snapshots.every.week")}</option>
              </select>
              {settings.every && (
                <>
                  <label htmlFor="backup-keep">{t("backups.keep")}</label>
                  <select
                    id="backup-keep"
                    value={settings.keep}
                    disabled={busy}
                    onChange={(e) => change({ keep: Number(e.target.value) })}
                  >
                    {[...new Set([1, 2, 3, 5, 7, 10, 14, 30, settings.keep])]
                      .sort((a, b) => (a ?? 0) - (b ?? 0))
                      .map((n) => (
                        <option key={n}>{n}</option>
                      ))}
                  </select>
                </>
              )}
            </div>
            {settings.every && <p className="muted">{t("backups.scheduleHint")}</p>}
          </fieldset>
        )}
        {settings?.folder && (
          <>
            <div className="list backups-list">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("activity.when")}</th>
                    <th>{t("backups.size")}</th>
                    <th>{t("backups.origin")}</th>
                  </tr>
                </thead>
                <tbody>
                  {found?.backups.map((b) => (
                    <tr
                      key={b.file}
                      className={b.file === selected ? "selected" : undefined}
                      aria-selected={b.file === selected}
                      onClick={() => setSelected(b.file)}
                    >
                      <td>
                        {new Date(b.created * 1000).toLocaleString(i18n.language, {
                          dateStyle: "medium",
                          timeStyle: "short",
                        })}
                      </td>
                      <td>{formatSize(b.size)}</td>
                      <td>
                        {t(b.scheduled ? "backups.scheduled" : "backups.byHand")}
                        {b.missing.map((what) => (
                          <span key={what} className="backups-missing">
                            {t(`backups.missing.${what}`)}
                          </span>
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="backups-buttons">
              <button
                type="button"
                className="button"
                disabled={busy || !canRun}
                onClick={() =>
                  void follow(
                    api.backUp(vm.uuid),
                    t("backups.task", { name: vm.name }),
                    t("backups.done", { name: vm.name }),
                  )
                }
              >
                {t("backups.now")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !chosen}
                onClick={() => chosen && onRestore(chosen.file)}
              >
                {t("backups.restore")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !chosen}
                onClick={() =>
                  chosen &&
                  void follow(
                    api.checkBackup(vm.uuid, chosen.file),
                    t("backups.checking", { name: vm.name }),
                    t("backups.intact", { name: vm.name }),
                  )
                }
              >
                {t("backups.check")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !chosen}
                onClick={() => chosen && setDeleting(chosen.file)}
              >
                {t("backups.delete")}
              </button>
            </div>
            <p className="muted">
              {found?.free === null
                ? t("backups.absent")
                : t("backups.free", { size: formatSize(found?.free ?? 0) })}
            </p>
            <CopyNotes
              key={settings.folder}
              sources={[{ local: vm }]}
              folder={settings.folder}
              whole
            />
            {!canRun && <p className="muted">{t("backups.offFirst")}</p>}
          </>
        )}
        <p className="muted">{t("backups.hint")}</p>
      </Dialog>
      {deleting && (
        <ConfirmDialog
          title={t("backups.delete")}
          confirmLabel={t("backups.delete")}
          onConfirm={() => api.deleteBackup(vm.uuid, deleting).then(() => load())}
          onClose={() => setDeleting(null)}
        >
          <p>{t("backups.deleteIntro")}</p>
          <p className="mono">{deleting}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
