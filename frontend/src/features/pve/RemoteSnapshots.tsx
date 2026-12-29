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
import { asError } from "./useNode";
import "../snapshots/SnapshotManager.css";

interface Props {
  remote: RemoteVm;
  onChanged: () => void;
  onClose: () => void;
}

const NAME = /^[A-Za-z][A-Za-z0-9_-]{1,39}$/;

/** The snapshots of a remote VM, kept by its server. */
export function RemoteSnapshots({ remote, onChanged, onClose }: Props) {
  const { t, i18n } = useTranslation();
  const { track } = useTasks();
  const { server, vm } = remote;
  const [snaps, setSnaps] = useState<PveSnapshot[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [memory, setMemory] = useState(false);
  const [confirming, setConfirming] = useState<"revert" | "delete" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const on = vm.state === "running" || vm.state === "paused";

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
          <div className="form">
            <label htmlFor="pve-snap-name">{t("snapshots.name")}</label>
            <input
              id="pve-snap-name"
              type="text"
              value={name}
              maxLength={40}
              onChange={(e) => setName(e.target.value)}
            />
            <label htmlFor="pve-snap-text">{t("snapshots.description")}</label>
            <input
              id="pve-snap-text"
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          {name !== "" && !NAME.test(name) && (
            <p className="field-error">{t("errors.pve.bad_snapshot_name")}</p>
          )}
          {on && !vm.container && (
            <label className="check">
              <input
                type="checkbox"
                checked={memory}
                onChange={(e) => setMemory(e.target.checked)}
              />
              {t("snapshots.memory")}
            </label>
          )}
          <button
            type="button"
            className="button"
            disabled={busy || !NAME.test(name) || snaps?.some((s) => s.name === name)}
            onClick={() => {
              follow(
                api.pveTakeSnapshot(server.id, vm.vmid, {
                  name,
                  description,
                  memory: on && memory,
                }),
                label,
                t("snapshots.taken", { name }),
              );
              setName("");
              setDescription("");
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
