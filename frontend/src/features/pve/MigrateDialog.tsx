import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveMigration } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { formatSize } from "../../i18n/units";
import type { RemoteVm } from "./pveContext";

interface Props {
  remote: RemoteVm;
  onDone: () => void;
  onClose: () => void;
}

/** To another node of the cluster, without stopping a VM that runs. */
export function MigrateDialog({ remote, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const { server, vm } = remote;
  const form = useId();
  const title = t("pve.migrateTitle", { name: vm.name });
  const [plan, setPlan] = useState<PveMigration | null>(null);
  const [node, setNode] = useState("");
  const [storage, setStorage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    api.pveMigration(server.id, vm.vmid).then(
      (found) => {
        if (gone) return;
        setPlan(found);
        setNode(found.targets[0]?.node ?? "");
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

  const target = plan?.targets.find((n) => n.node === node);
  // Its storages exist there too: the disks may go to the same names.
  const same = target !== undefined && target.missing.length === 0;
  const place = target?.storages.some((s) => s.name === storage) ? storage : "";
  const ready = target !== undefined && plan?.held_by.length === 0 && (same || place !== "");

  const submit = () => {
    setBusy(true);
    api.pveMigrate(server.id, vm.vmid, { node, storage: place || null }).then(
      (task) => {
        track(
          task,
          t("pve.migrateTask", { name: vm.name, node }),
          t("pve.migrateDone", { name: vm.name, node }),
          onDone,
        );
        onClose();
      },
      (err: unknown) => {
        setBusy(false);
        notifyError(title, err);
      },
    );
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
            onClick={submit}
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
        {t(vm.state === "shutoff" ? "pve.migrateOff" : "pve.migrateLive", { node: vm.node })}
      </p>
      <div className="form">
        <label htmlFor={`${form}-node`}>{t("pve.migrateNode")}</label>
        <select
          id={`${form}-node`}
          value={node}
          disabled={!plan}
          onChange={(e) => setNode(e.target.value)}
        >
          {plan?.targets.map((n) => (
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
      {plan !== null && plan.held_by.length > 0 && (
        <p className="note note-error">{t("pve.migrateHeld", { what: plan.held_by.join(", ") })}</p>
      )}
      {target && !same && (
        <p className="dialog-muted">
          {t("pve.migrateMissing", { node, storages: target.missing.join(", ") })}
        </p>
      )}
      {plan !== null && plan.local_size > 0 && (
        <p className="dialog-muted">
          {t("pve.migrateCopied", { size: formatSize(plan.local_size) })}
        </p>
      )}
    </Dialog>
  );
}
