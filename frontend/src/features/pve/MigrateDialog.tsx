import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveMigration } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { formatSize } from "../../i18n/units";
import type { RemoteVm } from "./pveContext";

interface Props {
  /** Of one server. */
  remotes: RemoteVm[];
  onDone: () => void;
  onClose: () => void;
}

/** A node every one of them can go to. */
const common = (plans: PveMigration[], node: string) =>
  plans.every((p) => p.targets.some((n) => n.node === node));

/** To another node of the cluster, without stopping the VMs that run. */
export function MigrateDialog({ remotes, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const form = useId();
  const title = t("pve.migrateTitle", { name: remotes.map((r) => r.vm.name).join(", ") });
  const [plans, setPlans] = useState<PveMigration[] | null>(null);
  const [node, setNode] = useState("");
  const [storage, setStorage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    Promise.all(remotes.map((r) => api.pveMigration(r.server.id, r.vm.vmid))).then(
      (found) => {
        if (gone) return;
        setPlans(found);
        setNode(found[0]?.targets.find((n) => common(found, n.node))?.node ?? "");
      },
      (err: unknown) => {
        if (gone) return;
        notifyError(title, err);
        onClose();
      },
    );
    return () => {
      gone = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load once
  }, []);

  const targets = plans?.[0]?.targets.filter((n) => common(plans, n.node));
  const target = targets?.find((n) => n.node === node);
  const missing = [
    ...new Set(plans?.flatMap((p) => p.targets.find((n) => n.node === node)?.missing ?? []) ?? []),
  ];
  const held = plans?.flatMap((p) => p.held_by) ?? [];
  const size = plans?.reduce((sum, p) => sum + p.local_size, 0) ?? 0;
  // Its storages exist there too: the disks may go to the same names.
  const same = target !== undefined && missing.length === 0;
  const place = target?.storages.some((s) => s.name === storage) ? storage : "";
  const ready = target !== undefined && held.length === 0 && (same || place !== "");

  const submit = async () => {
    setBusy(true);
    for (const { server, vm } of remotes) {
      try {
        const task = await api.pveMigrate(server.id, vm.vmid, { node, storage: place || null });
        track(
          task,
          t("pve.migrateTask", { name: vm.name, node }),
          t("pve.migrateDone", { name: vm.name, node }),
          onDone,
        );
      } catch (err) {
        notifyError(t("pve.migrateTitle", { name: vm.name }), err);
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
      title={title}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!ready || busy}
            onClick={() => void submit()}
          >
            {t("pve.migrateButton")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p className="dialog-muted">
        {t(remotes.every((r) => r.vm.state === "shutoff") ? "pve.migrateOff" : "pve.migrateLive", {
          node: [...new Set(remotes.map((r) => r.vm.node))].join(", "),
        })}
      </p>
      <div className="form">
        <label htmlFor={`${form}-node`}>{t("pve.migrateNode")}</label>
        <select
          id={`${form}-node`}
          value={node}
          disabled={!plans}
          onChange={(e) => setNode(e.target.value)}
        >
          {targets?.map((n) => (
            <option key={n.node}>{n.node}</option>
          ))}
        </select>
        <label htmlFor={`${form}-storage`}>{t("pve.migrateStorage")}</label>
        <select
          id={`${form}-storage`}
          value={place}
          disabled={!target}
          onChange={(e) => setStorage(e.target.value)}
        >
          <option value="">{t(same ? "pve.migrateSame" : "pve.migrateChoose")}</option>
          {target?.storages.map((s) => (
            <option key={s.name} value={s.name}>
              {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
            </option>
          ))}
        </select>
      </div>
      {held.length > 0 && (
        <p className="note note-error">{t("pve.migrateHeld", { what: held.join(", ") })}</p>
      )}
      {target && !same && (
        <p className="dialog-muted">
          {t("pve.migrateMissing", { node, storages: missing.join(", ") })}
        </p>
      )}
      {size > 0 && (
        <p className="dialog-muted">{t("pve.migrateCopied", { size: formatSize(size) })}</p>
      )}
    </Dialog>
  );
}
