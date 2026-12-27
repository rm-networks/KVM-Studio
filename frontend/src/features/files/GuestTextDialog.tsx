import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { hostClipboard } from "../../platform/hostClipboard";
import { GuestAccountFields } from "./GuestAccountFields";
import { guestAccount, keepGuestAccount } from "./guestAccounts";

interface Props {
  name: string;
  server: string;
  vmid: number;
  /** What the account of the guest is remembered under. */
  tab: string;
  onClose: () => void;
}

/** The clipboard of a VM of an ESXi server, whose console carries no text. */
export function GuestTextDialog({ name, server, vmid, tab, onClose }: Props) {
  const { t } = useTranslation();
  const id = useId();
  const [account, setAccount] = useState(() => guestAccount(tab));
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<"sent" | "fetched" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    let live = true;
    void hostClipboard.read().then((held) => live && held && setText((now) => now || held));
    return () => {
      live = false;
    };
  }, []);

  const run = (what: "sent" | "fetched", work: Promise<unknown>) => {
    setBusy(true);
    setDone(null);
    setError(null);
    work
      .then(
        () => {
          keepGuestAccount(tab, account);
          setDone(what);
        },
        (err: unknown) =>
          setError(err instanceof ApiError ? err : new ApiError(0, "http.error", String(err))),
      )
      .finally(() => setBusy(false));
  };
  const send = () => run("sent", api.esxiSendText(server, vmid, { ...account, text }));
  const fetch = () =>
    run(
      "fetched",
      api.esxiFetchText(server, vmid, account).then((found) => {
        setText(found.text);
        return hostClipboard.write(found.text);
      }),
    );

  const known = account.user !== "" && !busy;
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("guestText.title", { name })}
      width={620}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={!known || text === ""}
            onClick={send}
          >
            {t("guestText.send")}
          </button>
          <button type="button" className="button" disabled={!known} onClick={fetch}>
            {t("guestText.fetch")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </>
      }
    >
      <div className="form">
        <GuestAccountFields account={account} onChange={setAccount} />
        <label htmlFor={`${id}-text`}>{t("guestText.text")}</label>
        <textarea
          id={`${id}-text`}
          rows={8}
          spellCheck={false}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setDone(null);
          }}
        />
      </div>
      <p className="muted" role="status">
        {t(busy ? "guestText.busy" : done ? `guestText.${done}` : "guestText.hint")}
      </p>
      {error && <ErrorMessage error={error} />}
    </Dialog>
  );
}
