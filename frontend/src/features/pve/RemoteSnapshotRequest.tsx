import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveSnapshot, type TaskInfo } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import type { RemoteVm } from "./pveContext";
import { NAME, type NewSnapshot, NOTHING } from "./newSnapshot";
import { SnapshotFields } from "./SnapshotFields";

interface Props {
  remote: RemoteVm;
  kind: "take" | "revert";
  onChanged: () => void;
  onClose: () => void;
}

/** Toolbar, on a VM of a server: take a snapshot, or go back to the current one. */
export function RemoteSnapshotRequest({ remote, kind, onChanged, onClose }: Props) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const { track } = useTasks();
  const { server, vm } = remote;
  const [snaps, setSnaps] = useState<PveSnapshot[] | null>(null);
  const [next, setNext] = useState<NewSnapshot>(NOTHING);
  const current = snaps?.find((s) => s.current);

  useEffect(() => {
    let cancelled = false;
    api.pveSnapshots(server.id, vm.vmid).then(
      (found) => {
        if (cancelled) return;
        if (kind === "revert" && !found.some((s) => s.current)) {
          notify(t("snapshots.revert"), t("snapshots.noCurrent", { name: vm.name }));
          onClose();
          return;
        }
        let n = found.length + 1;
        while (found.some((s) => s.name === t("snapshots.defaultName", { n }))) n += 1;
        setNext({ ...NOTHING, name: t("snapshots.defaultName", { n }) });
        setSnaps(found);
      },
      (err: unknown) => {
        if (cancelled) return;
        notifyError(t("snapshots.title", { name: vm.name }), err);
        onClose();
      },
    );
    return () => {
      cancelled = true;
    };
  }, [server.id, vm.vmid, vm.name, kind, notify, notifyError, onClose, t]);

  const start = (work: Promise<TaskInfo>, done: string) => {
    onClose();
    work.then(
      (task) => track(task, t("snapshots.started", { name: vm.name }), done, onChanged),
      (err: unknown) => notifyError(t(`snapshots.${kind}`), err),
    );
  };

  if (snaps === null) return null;
  if (kind === "revert")
    return (
      <ConfirmDialog
        title={t("snapshots.revert")}
        message={t(
          current?.memory_left ? "snapshots.confirmRevertCold" : "snapshots.confirmRevert",
          { name: vm.name, snapshot: current?.name },
        )}
        confirmLabel={t("snapshots.revert")}
        danger
        onCancel={onClose}
        onConfirm={() => {
          const name = current?.name ?? "";
          start(
            api.pveRevertSnapshot(server.id, vm.vmid, name),
            t("pve.snapshotRestored", { name }),
          );
        }}
      />
    );
  const taken = snaps.some((s) => s.name === next.name);
  return (
    <Dialog
      open
      width={480}
      onOpenChange={(open) => !open && onClose()}
      title={t("snapshots.takeTitle", { name: vm.name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!NAME.test(next.name) || taken}
            onClick={() =>
              start(
                api.pveTakeSnapshot(server.id, vm.vmid, next),
                t("snapshots.taken", { name: next.name }),
              )
            }
          >
            {t("snapshots.takeButton")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <SnapshotFields remote={remote} value={next} onChange={setNext} />
      {taken && <p className="field-error">{t("snapshots.nameTaken")}</p>}
    </Dialog>
  );
}
