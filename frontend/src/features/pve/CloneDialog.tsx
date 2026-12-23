import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";
import type { RemoteVm } from "./pveContext";
import { asRemoteName, isRemoteName } from "./useNode";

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
  const [name, setName] = useState(asRemoteName(t("pve.cloneName", { name: vm.name })));
  const [full, setFull] = useState(!vm.template);
  const [busy, setBusy] = useState(false);

  const submit = () => {
    setBusy(true);
    api.pveClone(server.id, vm.vmid, { name, full }).then(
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
            disabled={!isRemoteName(name) || busy}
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
    </Dialog>
  );
}
