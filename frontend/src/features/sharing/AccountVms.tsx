import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type SharingAccount, type VmSummary } from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useNotifier } from "../../components/notifier";
import "./AccountVms.css";

interface Props {
  account: SharingAccount;
  /** null: every VM. */
  onSave: (vms: string[] | null) => Promise<unknown>;
  onClose: () => void;
}

/** The VMs an account of LAN sharing reaches: all of them, or those ticked. */
export function AccountVms({ account, onSave, onClose }: Props) {
  const { t } = useTranslation();
  const [known, setKnown] = useState<VmSummary[] | null>(null);
  const { notifyError } = useNotifier();
  const [all, setAll] = useState(account.vms === null);
  const [chosen, setChosen] = useState(() => new Set(account.vms ?? []));
  const title = t("sharing.vmsTitle", { name: account.name });

  useEffect(() => {
    api.listVms().then(setKnown, (err: unknown) => {
      notifyError(title, err);
      onClose();
    });
    // Once: the list as it is when the dialog opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const toggle = (uuid: string) =>
    setChosen((before) => {
      const next = new Set(before);
      if (!next.delete(uuid)) next.add(uuid);
      return next;
    });

  return (
    <ConfirmDialog
      title={title}
      confirmLabel={t("common.ok")}
      onConfirm={() =>
        // A VM deleted since then leaves the list.
        onSave(all ? null : (known ?? []).map((vm) => vm.uuid).filter((id) => chosen.has(id)))
      }
      onClose={onClose}
      ready={known !== null}
    >
      <label className="prefs-check">
        <input type="radio" name="account-vms" checked={all} onChange={() => setAll(true)} />
        {t("sharing.allVms")}
      </label>
      <label className="prefs-check">
        <input type="radio" name="account-vms" checked={!all} onChange={() => setAll(false)} />
        {t("sharing.someVms")}
      </label>
      <ul className="account-vms">
        {known?.map((vm) => (
          <li key={vm.uuid}>
            <label className="prefs-check">
              <input
                type="checkbox"
                disabled={all}
                checked={!all && chosen.has(vm.uuid)}
                onChange={() => toggle(vm.uuid)}
              />
              <span>{vm.name}</span>
              {vm.folder && <span className="prefs-muted">{vm.folder}</span>}
            </label>
          </li>
        ))}
      </ul>
      <p className="prefs-muted">{t("sharing.someVmsHint")}</p>
    </ConfirmDialog>
  );
}
