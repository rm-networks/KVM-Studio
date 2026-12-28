import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { formatSize } from "../../i18n/units";
import { MODES, type BackupMode } from "./backups";
import type { RemoteVm } from "./pveContext";
import { useNode } from "./useNode";

interface Props {
  /** Of one server. */
  remotes: RemoteVm[];
  onClose: () => void;
}

/** Backs VMs up on a storage of their server, now. */
export function BackupDialog({ remotes, onClose }: Props) {
  const { t } = useTranslation();
  const { track } = useTasks();
  const { notifyError } = useNotifier();
  const form = useId();
  const choice = useNode(remotes[0]?.server.id);
  const storages = choice.resources?.storages.filter((s) => s.content.includes("backup")) ?? [];
  const [chosen, setStorage] = useState("");
  const storage = storages.some((s) => s.name === chosen) ? chosen : (storages[0]?.name ?? "");
  const [mode, setMode] = useState<BackupMode>("snapshot");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const names = remotes.map((r) => r.vm.name).join(", ");

  const submit = async () => {
    setBusy(true);
    for (const { server, vm } of remotes) {
      try {
        const task = await api.pveBackup(server.id, vm.vmid, { storage, mode, notes });
        track(
          task,
          t("serverBackups.task", { name: vm.name }),
          t("serverBackups.done", { name: vm.name }),
        );
      } catch (err) {
        notifyError(t("serverBackups.title", { name: vm.name }), err);
        if (remotes.length === 1) {
          setBusy(false);
          return;
        }
      }
    }
    onClose();
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("serverBackups.title", { name: names })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !storage}
            onClick={() => void submit()}
          >
            {t("serverBackups.now")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {choice.error && <ErrorMessage error={choice.error} />}
      {choice.resources && storages.length === 0 && (
        <p className="note note-warn">{t("serverBackups.noStorage")}</p>
      )}
      <div className="form">
        <label htmlFor={`${form}-storage`}>{t("pve.storage")}</label>
        <select id={`${form}-storage`} value={storage} onChange={(e) => setStorage(e.target.value)}>
          {storages.map((s) => (
            <option key={s.name} value={s.name}>
              {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
            </option>
          ))}
        </select>
        <label htmlFor={`${form}-mode`}>{t("serverBackups.mode")}</label>
        <select
          id={`${form}-mode`}
          value={mode}
          onChange={(e) => setMode(e.target.value as BackupMode)}
        >
          {MODES.map((m) => (
            <option key={m} value={m}>
              {t(`serverBackups.modes.${m}`)}
            </option>
          ))}
        </select>
        <label htmlFor={`${form}-notes`}>{t("serverBackups.notes")}</label>
        <input
          id={`${form}-notes`}
          type="text"
          value={notes}
          maxLength={1024}
          onChange={(e) => setNotes(e.target.value)}
        />
      </div>
    </Dialog>
  );
}
