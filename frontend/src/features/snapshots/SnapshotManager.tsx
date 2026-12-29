import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Camera, MapPin } from "../../icons";
import { api, type LostSnapshot, type Snapshot, type VmSummary } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { features } from "../../platform/features";
import { formatSize } from "../../i18n/units";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { shownName } from "./names";
import { AutoSnapshots } from "./AutoSnapshots";
import { EditSnapshotDialog } from "./EditSnapshotDialog";
import { treeRows } from "./snapshotTree";
import { TakeSnapshotDialog } from "./TakeSnapshotDialog";
import "./SnapshotManager.css";

type Pending =
  | { kind: "take" }
  | { kind: "edit"; snap: Snapshot }
  | { kind: "revert" | "delete" | "lost"; name: string; shown: string; cold?: boolean }
  | null;

/** The name to show for a snapshot. */

export function SnapshotManager({ vm, onClose }: { vm: VmSummary; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const { notifyError } = useNotifier();
  const { tasks, track } = useTasks();
  // A snapshot of this VM still being written, maybe after the manager was reopened.
  const writing = tasks.some((x) => x.info.kind === "snapshot" && x.info.result.vm === vm.uuid);
  const [snaps, setSnaps] = useState<Snapshot[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending>(null);
  const [busy, setBusy] = useState(false);
  const [lost, setLost] = useState<LostSnapshot[]>([]);

  const load = useCallback(
    () =>
      api
        .snapshots(vm.uuid)
        .then(setSnaps)
        .catch((err: unknown) => {
          setSnaps([]);
          notifyError(t("snapshots.title", { name: vm.name }), err);
        }),
    [vm.uuid, vm.name, notifyError, t],
  );

  const loadLost = useCallback(
    () =>
      api
        .lostSnapshots(vm.uuid)
        .then(setLost)
        .catch(() => setLost([])),
    [vm.uuid],
  );

  useEffect(() => {
    void load();
    void loadLost();
  }, [load, loadLost]);

  const run = (title: string, action: () => Promise<unknown>) => {
    setBusy(true);
    action()
      .catch((err: unknown) => notifyError(title, err))
      .finally(() => {
        setBusy(false);
        void load();
        void loadLost();
      });
  };

  const rows = treeRows(snaps ?? []);
  const current = snaps?.find((s) => s.current)?.name ?? null;
  const snap = snaps?.find((s) => s.name === selected) ?? null;
  const date = (seconds: number) =>
    new Date(seconds * 1000).toLocaleString(i18n.language, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  // "You are here" sits under the current snapshot, or at the top without one.
  const hereDepth = current ? (rows.find((r) => r.snap.name === current)?.depth ?? -1) + 1 : 0;
  const here = (
    <li key="here" className="snap-row snap-here" style={{ paddingLeft: 8 + hereDepth * 18 }}>
      <MapPin aria-hidden />
      {t("snapshots.youAreHere")}
    </li>
  );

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
        <div className="snap-manager">
          <ul className="list snap-tree" role="listbox" aria-label={t("snapshots.list")}>
            {current === null && here}
            {rows.map(({ snap: s, depth }) => [
              <li
                key={s.name}
                role="option"
                aria-selected={s.name === selected}
                className="list-row snap-row"
                style={{ paddingLeft: 8 + depth * 18 }}
                onClick={() => setSelected(s.name)}
              >
                <Camera aria-hidden />
                <span className="snap-label">{shownName(s)}</span>
                <span className="muted snap-date">{date(s.created)}</span>
              </li>,
              s.name === current ? here : null,
            ])}
            {snaps !== null && snaps.length === 0 && (
              <li className="list-empty">{t("snapshots.none")}</li>
            )}
          </ul>
          <div className="snap-side">
            {snap ? (
              <>
                <h3 className="snap-name">{shownName(snap)}</h3>
                <p className="muted">
                  {date(snap.created)} ·{" "}
                  {t(
                    snap.memory_left
                      ? "snapshots.takenCold"
                      : snap.state === "shutoff"
                        ? "snapshots.takenOff"
                        : "snapshots.takenOn",
                  )}
                </p>
                {snap.label && (
                  <p className="muted">{t("snapshots.inDisk", { name: snap.name })}</p>
                )}
                {snap.size ? (
                  <p className="muted">
                    {t("snapshots.memorySize", { size: formatSize(snap.size) })}
                  </p>
                ) : null}
                <p className="snap-description">
                  {snap.description || (
                    <span className="muted">{t("snapshots.noDescription")}</span>
                  )}
                </p>
              </>
            ) : (
              <p className="muted">{t("snapshots.pick")}</p>
            )}
            <div className="snap-buttons">
              <button
                type="button"
                className="button"
                disabled={busy || writing}
                onClick={() => setPending({ kind: "take" })}
              >
                {t("snapshots.take")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !snap}
                onClick={() => snap && setPending({ kind: "edit", snap })}
              >
                {t("snapshots.edit")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !snap}
                onClick={() =>
                  snap &&
                  setPending({
                    kind: "revert",
                    name: snap.name,
                    shown: shownName(snap),
                    cold: snap.memory_left,
                  })
                }
              >
                {t("snapshots.revert")}
              </button>
              <button
                type="button"
                className="button"
                disabled={busy || !snap}
                onClick={() =>
                  snap && setPending({ kind: "delete", name: snap.name, shown: shownName(snap) })
                }
              >
                {t("snapshots.delete")}
              </button>
            </div>
            {(busy || writing) && <p className="muted">{t("snapshots.working")}</p>}
          </div>
        </div>
        {lost.map((s) => (
          <div key={s.name} className="note note-warn snap-lost">
            <span>
              {t("snapshots.lost", {
                name: s.name,
                about: [date(s.created), s.size ? formatSize(s.size) : ""]
                  .filter(Boolean)
                  .join(", "),
              })}
            </span>
            <button
              type="button"
              className="button"
              disabled={busy || vm.state !== "shutoff"}
              onClick={() => setPending({ kind: "lost", name: s.name, shown: s.name })}
            >
              {t("snapshots.delete")}
            </button>
          </div>
        ))}
        {features().snapshots_with_memory && !vm.template && <AutoSnapshots uuid={vm.uuid} />}
        <p className="muted">{t("snapshots.hint")}</p>
        <p className="muted">{t("snapshots.notBackup")}</p>
      </Dialog>
      {pending?.kind === "take" && (
        <TakeSnapshotDialog
          vm={vm}
          existing={(snaps ?? []).map((s) => s.name)}
          onTake={(name, description, memory) =>
            run(t("snapshots.take"), () =>
              api
                .takeSnapshot(vm.uuid, name, description, memory)
                .then((info) =>
                  track(
                    info,
                    t("snapshots.started", { name: vm.name }),
                    t("snapshots.taken", { name }),
                    () => void load(),
                  ),
                ),
            )
          }
          onClose={() => setPending(null)}
        />
      )}
      {pending?.kind === "edit" && (
        <EditSnapshotDialog
          snap={pending.snap}
          onSave={(label, description) =>
            run(t("snapshots.edit"), () =>
              api.describeSnapshot(vm.uuid, pending.snap.name, label, description),
            )
          }
          onClose={() => setPending(null)}
        />
      )}
      {pending && pending.kind !== "take" && pending.kind !== "edit" && (
        <ConfirmDialog
          title={pending.kind === "revert" ? t("snapshots.revert") : t("snapshots.delete")}
          message={
            pending.kind === "revert"
              ? t(pending.cold ? "snapshots.confirmRevertCold" : "snapshots.confirmRevert", {
                  name: vm.name,
                  snapshot: pending.shown,
                })
              : t("snapshots.confirmDelete", { snapshot: pending.shown })
          }
          confirmLabel={pending.kind === "revert" ? t("snapshots.revert") : t("snapshots.delete")}
          danger
          onCancel={() => setPending(null)}
          onConfirm={() => {
            const { kind, name } = pending;
            setPending(null);
            run(kind === "revert" ? t("snapshots.revert") : t("snapshots.delete"), () =>
              kind === "revert"
                ? api.revertSnapshot(vm.uuid, name)
                : kind === "lost"
                  ? api.deleteLostSnapshot(vm.uuid, name)
                  : api.deleteSnapshot(vm.uuid, name),
            );
          }}
        />
      )}
    </>
  );
}
