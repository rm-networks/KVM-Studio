import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type AccountChange, type SharingAccount } from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useNotifier } from "../../components/notifier";
import { AccountVms } from "./AccountVms";

const NAME = /^[a-z0-9][a-z0-9._-]{0,31}$/;
const MIN_PASSWORD = 8;

interface Props {
  accounts: SharingAccount[];
  onChange: () => Promise<unknown>;
}

type Role = SharingAccount["role"];

/** The accounts of LAN sharing: who signs in, and what they may do. */
export function Accounts({ accounts, onChange }: Props) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [name, setName] = useState(accounts.length ? "" : "guest");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>("guest");
  const [choosing, setChoosing] = useState<SharingAccount | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const account = name.trim().toLowerCase();
  const known = accounts.find((a) => a.name === account);

  const save = (who: string, change: AccountChange) => {
    setBusy(true);
    return api
      .putAccount(who, change)
      .then(() => {
        notify(t("sharing.saved", { name: who }));
        return onChange();
      })
      .catch((err: unknown) => {
        notifyError(t("sharing.accounts"), err);
        throw err;
      })
      .finally(() => setBusy(false));
  };
  const add = () =>
    save(account, { role: known?.role ?? role, password }).then(
      () => {
        setName("");
        setPassword("");
      },
      () => undefined,
    );
  const roles = (["guest", "viewer"] as const).map((id) => (
    <option key={id} value={id}>
      {t(`sharing.role.${id}`)}
    </option>
  ));

  return (
    <fieldset className="group prefs-indent">
      <legend>{t("sharing.accounts")}</legend>
      {accounts.length > 0 && (
        <table className="table table-controls">
          <tbody>
            {accounts.map((a) => (
              <tr key={a.name}>
                <td>{a.name}</td>
                <td>
                  <select
                    aria-label={t("sharing.roleOf", { name: a.name })}
                    value={a.role}
                    disabled={busy}
                    onChange={(e) =>
                      void save(a.name, { role: e.target.value as Role }).catch(() => undefined)
                    }
                  >
                    {roles}
                  </select>
                </td>
                <td>
                  <button
                    type="button"
                    className="button"
                    aria-label={t("sharing.vmsOf", { name: a.name })}
                    onClick={() => setChoosing(a)}
                  >
                    {a.vms ? t("sharing.vms", { count: a.vms.length }) : t("sharing.allVms")}
                  </button>
                </td>
                <td>
                  <button type="button" className="button" onClick={() => setRemoving(a.name)}>
                    {t("sharing.remove")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <label className="prefs-field prefs-inline">
        <span>{t("sharing.name")}</span>
        <input
          type="text"
          autoComplete="off"
          value={name}
          maxLength={32}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label className="prefs-field prefs-inline">
        <span>{t("sharing.password")}</span>
        <input
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {!known && (
        <label className="prefs-field prefs-inline">
          <span>{t("sharing.rights")}</span>
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {roles}
          </select>
        </label>
      )}
      <button
        type="button"
        className="button"
        disabled={busy || !NAME.test(account) || password.length < MIN_PASSWORD}
        onClick={() => void add()}
      >
        {t(known ? "sharing.setPassword" : "sharing.add")}
      </button>
      <p className="prefs-muted">{t(accounts.length ? "sharing.hint" : "sharing.noAccount")}</p>
      {choosing && (
        <AccountVms
          account={choosing}
          onSave={(vms) => save(choosing.name, { role: choosing.role, vms })}
          onClose={() => setChoosing(null)}
        />
      )}
      {removing && (
        <ConfirmDialog
          title={t("sharing.removeTitle", { name: removing })}
          confirmLabel={t("sharing.remove")}
          onConfirm={() => api.deleteAccount(removing).then(onChange)}
          onClose={() => setRemoving(null)}
        >
          <p>{t("sharing.removeBody")}</p>
        </ConfirmDialog>
      )}
    </fieldset>
  );
}
