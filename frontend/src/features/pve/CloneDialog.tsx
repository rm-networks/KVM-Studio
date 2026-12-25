import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type PveNode } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import { formatSize } from "../../i18n/units";
import type { RemoteVm } from "./pveContext";
import { asRemoteName, diskStorages, isRemoteName } from "./useNode";

interface Props {
  remote: RemoteVm;
  onDone: () => void;
  onClose: () => void;
}

/** A copy on the server itself; only a template can be the base of a linked one. */
export function CloneDialog({ remote, onDone, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const { track } = useTasks();
  const { server, vm } = remote;
  const form = useId();
  const [name, setName] = useState(asRemoteName(t("pve.cloneName", { name: vm.name })));
  const [full, setFull] = useState(!vm.template);
  const [vmid, setVmid] = useState<number | null>(null);
  const [storage, setStorage] = useState("");
  const [pool, setPool] = useState("");
  const [resources, setResources] = useState<PveNode | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let gone = false;
    api.pveNode(server.id, vm.node).then(
      (found) => !gone && setResources(found),
      (err: unknown) => !gone && notifyError(t("pve.cloneTitle", { name: vm.name }), err),
    );
    return () => {
      gone = true;
    };
  }, [server.id, vm.node, vm.name, notifyError, t]);
  const validId = vmid === null || (vmid >= 100 && vmid <= 999999999);

  const submit = () => {
    setBusy(true);
    const place = { vmid, storage: full && storage ? storage : null, pool: pool || null };
    api.pveClone(server.id, vm.vmid, { name, full, ...place }).then(
      (task) => {
        track(task, t("pve.cloneTask", { name: vm.name }), t("pve.cloneDone", { name }), onDone);
        onClose();
      },
      (err: unknown) => {
        setBusy(false);
        notifyError(t("pve.cloneTitle", { name: vm.name }), err);
      },
    );
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.cloneTitle", { name: vm.name })}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!isRemoteName(name) || !validId || busy}
            onClick={submit}
          >
            {t("pve.clone")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <label className="field">
        <span>{t("pve.name")}</span>
        <input type="text" value={name} maxLength={63} onChange={(e) => setName(e.target.value)} />
      </label>
      {!isRemoteName(name) && <p className="field-error">{t("errors.pve.bad_name")}</p>}
      {vm.template && (
        <>
          <label className="check">
            <input type="radio" checked={!full} onChange={() => setFull(false)} />
            {t("pve.linkedClone")}
          </label>
          <label className="check">
            <input type="radio" checked={full} onChange={() => setFull(true)} />
            {t("pve.fullClone")}
          </label>
        </>
      )}
      <div className="form">
        <label htmlFor={`${form}-vmid`}>{t("pve.vmid")}</label>
        <input
          id={`${form}-vmid`}
          type="number"
          min={100}
          max={999999999}
          value={vmid ?? ""}
          placeholder={resources ? `${resources.next_id}` : ""}
          onChange={(e) => setVmid(e.target.value ? Number(e.target.value) : null)}
        />
        <label htmlFor={`${form}-storage`}>{t("pve.storage")}</label>
        <select
          id={`${form}-storage`}
          value={full ? storage : ""}
          disabled={!full || !resources}
          onChange={(e) => setStorage(e.target.value)}
        >
          <option value="">{t("pve.sameStorage")}</option>
          {diskStorages(resources).map((s) => (
            <option key={s.name} value={s.name}>
              {t("pve.storageFree", { name: s.name, free: formatSize(s.free) })}
            </option>
          ))}
        </select>
        <label htmlFor={`${form}-pool`}>{t("pve.pool")}</label>
        <select
          id={`${form}-pool`}
          value={pool}
          disabled={!resources}
          onChange={(e) => setPool(e.target.value)}
        >
          <option value="">{t("pve.noPool")}</option>
          {resources?.pools.map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      </div>
    </Dialog>
  );
}
