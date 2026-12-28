import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { shownName } from "../pve/address";
import type { GroupVm } from "./selectionContext";
import "../vm/DeleteDialog.css";

const nameOf = (vm: GroupVm) => ("local" in vm ? vm.local.name : vm.remote.vm.name);
const stateOf = (vm: GroupVm) => ("local" in vm ? vm.local.state : vm.remote.vm.state);

/** Deletes several VMs with their disks, one after the other. Those still on are left. */
export function GroupDeleteDialog({ vms, onClose }: { vms: GroupVm[]; onClose: () => void }) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [files, setFiles] = useState<ReadonlyMap<string, string[]>>(new Map());
  const [unread, setUnread] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const off = vms.filter((vm) => stateOf(vm) === "shutoff");
  const ready = off.every((vm) => "remote" in vm || files.has(vm.id));

  useEffect(() => {
    for (const vm of vms) {
      if (!("local" in vm) || vm.local.state !== "shutoff") continue;
      api.deletionPlan(vm.local.uuid).then(
        (plan) => setFiles((all) => new Map(all).set(vm.id, plan.delete)),
        () => setUnread((all) => new Set(all).add(vm.id)),
      );
    }
  }, [vms]);

  const confirm = async () => {
    setBusy(true);
    for (const vm of off) {
      try {
        if ("remote" in vm) await api.pveDelete(vm.remote.server.id, vm.remote.vm.vmid);
        else {
          const { failed } = await api.deleteVm(vm.local.uuid, true);
          if (failed.length) notify(t("delete.partial", { name: nameOf(vm) }), failed.join("\n"));
        }
      } catch (err) {
        notifyError(t("delete.failed", { name: nameOf(vm) }), err);
      }
    }
    onClose();
  };

  return (
    <Dialog
      open
      width={620}
      onOpenChange={(open) => !open && !busy && onClose()}
      title={t("group.deleteTitle")}
      buttons={
        <>
          <button
            type="button"
            className="button button-danger"
            disabled={busy || !ready || off.length === 0}
            onClick={() => void confirm()}
          >
            {t("group.deleteButton", { count: off.length })}
          </button>
          <button type="button" className="button" disabled={busy} autoFocus onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <p>{t("group.deleteIntro")}</p>
      <table className="table">
        <thead>
          <tr>
            <th>{t("pve.name")}</th>
            <th>{t("group.where")}</th>
            <th>{t("group.erased")}</th>
          </tr>
        </thead>
        <tbody>
          {vms.map((vm) => (
            <tr key={vm.id}>
              <td>{nameOf(vm)}</td>
              <td>{"remote" in vm ? shownName(vm.remote.server) : t("activity.thisComputer")}</td>
              <td title={files.get(vm.id)?.join("\n")}>
                {stateOf(vm) !== "shutoff" ? (
                  <span className="field-error">{t("group.stillOn")}</span>
                ) : unread.has(vm.id) ? (
                  <span className="field-error">{t("group.unread")}</span>
                ) : "remote" in vm ? (
                  t("group.itsDisks")
                ) : files.has(vm.id) ? (
                  t("delete.willDelete", { count: files.get(vm.id)?.length ?? 0 })
                ) : (
                  t("library.loading")
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Dialog>
  );
}
