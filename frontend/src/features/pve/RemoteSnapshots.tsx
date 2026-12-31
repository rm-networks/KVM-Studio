import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Camera } from "../../icons";
import { type ApiError, api, type PveSnapshot, type TaskInfo } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { treeRows } from "../snapshots/snapshotTree";
import type { RemoteVm } from "./pveContext";
import { NAME, type NewSnapshot, NOTHING } from "./newSnapshot";
import { SnapshotFields } from "./SnapshotFields";
import { asError } from "./useNode";
import "../snapshots/SnapshotManager.css";

interface Props {
  remote: RemoteVm;
  onChanged: () => void;
  onClose: () => void;
}

/** The snapshots of a remote VM, kept by its server. */
export function RemoteSnapshots({ remote, onChanged, onClose }: Props) {
  const { t, i18n } = useTranslation();
  const { track } = useTasks();
  const { server, vm } = remote;
  const [snaps, setSnaps] = useState<PveSnapshot[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [next, setNext] = useState<NewSnapshot>(NOTHING);
  const [confirming, setConfirming] = useState<"revert" | "delete" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () =>
      api.pveSnapshots(server.id, vm.vmid).then(setSnaps, (err: unknown) => setError(asError(err))),
    [server.id, vm.vmid],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const follow = (work: Promise<TaskInfo>, label: string, done: string) => {
    setBusy(true);
    setError(null);
    work.then(
      (task) =>
        track(task, label, done, () => {
          setBusy(false);
          void load();
          onChanged();
        }),
      (err: unknown) => {
        setBusy(false);
        setError(asError(err));
      },
    );
  };
  const snap = snaps?.find((s) => s.name === selected) ?? null;
  const label = t("snapshots.started", { name: vm.name });

  return (
    <>
      <Dialog
        open
        width={720}
        onOpenChange={(open) => !open && onClose()}
        title={t("snapshots.title", { name: vm.name })}
        buttons={
          <button type="button" className="button button-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        }
      >
        {error && <ErrorMessage error={error} />}
        <div className="snap-manager">
          <ul className="list snap-tree" role="listbox" aria-label={t("snapshots.list")}>
            {treeRows(snaps ?? []).map(({ snap: s, depth }) => (
              <li
                key={s.name}
                role="option"
                aria-selected={s.name === selected}
                className="list-row snap-row"
                style={{ paddingLeft: 8 + depth * 18 }}
                onClick={() => setSelected(s.name)}
              >
                <Camera aria-hidden />
                {s.name}
                {s.current && <span className="muted">({t("snapshots.youAreHere")})</span>}
              </li>
            ))}
            {snaps?.length === 0 && <li className="list-empty">{t("snapshots.none")}</li>}
          </ul>
          <div className="snap-side">
            {snap && (
              <>
                <h3 className="snap-name">{snap.name}</h3>
                <p className="muted">
                  {new Date(snap.created * 1000).toLocaleString(i18n.language, {
                    dateStyle: "medium",
                    timeStyle: "short",
                  })}
                  {snap.memory && `, ${t("snapshots.takenOn")}`}
                  {snap.memory_left && `, ${t("snapshots.takenCold")}`}
                </p>
                <p className="snap-description">
                  {snap.description || (
                    <span className="muted">{t("snapshots.noDescription")}</span>
                  )}
                </p>
              </>
            )}
            <div className="snap-buttons">
              <button
                type="button"
                className="button"
                disabled={busy || !snap}
                onClick={() => setConfirming("revert")}
              >
                {t("snapshots.revert")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !snap}
                onClick={() => setConfirming("delete")}
              >
                {t("snapshots.delete")}
              </button>
            </div>
            {busy && <p className="muted">{t("snapshots.working")}</p>}
          </div>
        </div>
        <fieldset className="group">
          <legend>{t("snapshots.takeButton")}</legend>
          <SnapshotFields remote={remote} value={next} onChange={setNext} />
          <button
            type="button"
            className="button"
            disabled={busy || !NAME.test(next.name) || snaps?.some((s) => s.name === next.name)}
            onClick={() => {
              follow(
                api.pveTakeSnapshot(server.id, vm.vmid, next),
                label,
                t("snapshots.taken", { name: next.name }),
              );
              setNext(NOTHING);
            }}
          >
            {t("snapshots.takeButton")}
          </button>
        </fieldset>
      </Dialog>
      {confirming && snap && (
        <ConfirmDialog
          title={t(`snapshots.${confirming}`)}
          message={
            confirming === "revert"
              ? t(snap.memory_left ? "snapshots.confirmRevertCold" : "snapshots.confirmRevert", {
                  name: vm.name,
                  snapshot: snap.name,
                })
              : t("snapshots.confirmDelete", { snapshot: snap.name })
          }
          confirmLabel={t(`snapshots.${confirming}`)}
          danger
          onCancel={() => setConfirming(null)}
          onConfirm={() => {
            setConfirming(null);
            const act = confirming === "revert" ? api.pveRevertSnapshot : api.pveDeleteSnapshot;
            follow(
              act(server.id, vm.vmid, snap.name),
              label,
              t(confirming === "revert" ? "pve.snapshotRestored" : "pve.snapshotDeleted", {
                name: snap.name,
              }),
            );
          }}
        />
      )}
    </>
  );
}
