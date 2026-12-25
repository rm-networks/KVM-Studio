import { type FormEvent, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { useNotifier } from "../../components/notifier";
import { MAX_NAME } from "./address";

interface Props {
  server: { host: string; name: string };
  onSubmit: (name: string) => Promise<unknown>;
  onClose: () => void;
}

/** How the person calls a server; empty, it goes by its address again. */
export function ServerNameDialog({ server, onSubmit, onClose }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const form = useId();
  const [name, setName] = useState(server.name);
  const [busy, setBusy] = useState(false);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    onSubmit(name.trim()).then(onClose, (err: unknown) => {
      setBusy(false);
      notifyError(t("pve.rename"), err);
    });
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.rename")}
      buttons={
        <>
          <button type="submit" form={form} className="button button-primary" disabled={busy}>
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <form id={form} onSubmit={submit}>
        <label className="field">
          <span>{t("pve.displayName")}</span>
          <input
            type="text"
            value={name}
            placeholder={server.host}
            maxLength={MAX_NAME}
            autoFocus
            onChange={(e) => setName(e.target.value)}
          />
        </label>
      </form>
    </Dialog>
  );
}
