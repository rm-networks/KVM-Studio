import { useId } from "react";
import { useTranslation } from "react-i18next";

import type { GuestAccount } from "./guestAccounts";

/** The account of the guest system, in a form of two columns. */
export function GuestAccountFields({
  account,
  onChange,
}: {
  account: GuestAccount;
  onChange: (account: GuestAccount) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <>
      <label htmlFor={`${id}-user`}>{t("scripts.user")}</label>
      <input
        id={`${id}-user`}
        type="text"
        value={account.user}
        autoComplete="off"
        spellCheck={false}
        onChange={(e) => onChange({ ...account, user: e.target.value })}
      />
      <label htmlFor={`${id}-password`}>{t("scripts.password")}</label>
      <input
        id={`${id}-password`}
        type="password"
        value={account.password}
        autoComplete="off"
        onChange={(e) => onChange({ ...account, password: e.target.value })}
      />
    </>
  );
}
