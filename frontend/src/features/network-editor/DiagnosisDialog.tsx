import { CircleCheck, CircleX, Info, TriangleAlert } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, ApiError, type Finding } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";

const ICONS = { ok: CircleCheck, info: Info, warn: TriangleAlert, fail: CircleX };
const PARTS = ["target", "host", "networks"] as const;

/** What is wrong with the network of this computer and of the VMs, in plain words. */
export function DiagnosisDialog({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const [host, setHost] = useState("");
  const [port, setPort] = useState("");
  const [found, setFound] = useState<Finding[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(true);

  const ask = useCallback(
    (to: string, on: string) =>
      api
        .diagnoseNetworks({ host: to, port: on ? Number(on) : null })
        .then(setFound, (err: unknown) => {
          if (err instanceof ApiError) setError(err);
        })
        .finally(() => setBusy(false)),
    [],
  );
  useEffect(() => void ask("", ""), [ask]);

  const valid = port === "" || (host.trim() !== "" && Number(port) >= 1 && Number(port) <= 65535);
  const run = (e?: FormEvent) => {
    e?.preventDefault();
    if (busy || !valid) return;
    setBusy(true);
    setError(null);
    void ask(host.trim(), port);
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("networks.check.title")}
      width={640}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !valid}
            onClick={() => run()}
          >
            {t(busy ? "networks.check.running" : "networks.check.run")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </>
      }
    >
      <p className="dialog-muted">{t("networks.check.intro")}</p>
      <form className="check-target" onSubmit={run}>
        <label>
          {t("networks.check.host")}{" "}
          <input
            type="text"
            value={host}
            maxLength={253}
            placeholder={t("networks.check.hostHint")}
            onChange={(e) => setHost(e.target.value)}
          />
        </label>
        <label>
          {t("networks.check.port")}{" "}
          <input
            type="number"
            min={1}
            max={65535}
            value={port}
            onChange={(e) => setPort(e.target.value)}
          />
        </label>
        <button type="submit" hidden />
      </form>
      {error && <ErrorMessage error={error} />}
      <div className="check-found" aria-busy={busy}>
        {PARTS.map((part) => {
          const rows = (found ?? []).filter((f) => f.part === part);
          if (rows.length === 0) return null;
          return (
            <section key={part}>
              <h3>{t(`networks.check.parts.${part}`)}</h3>
              <ul>
                {rows.map((f, i) => {
                  const Icon = ICONS[f.status];
                  const hint = `networks.check.hint.${f.code}`;
                  return (
                    <li key={i}>
                      <Icon
                        className={`check-${f.status}`}
                        role="img"
                        aria-label={t(`networks.check.status.${f.status}`)}
                      />
                      <div>
                        {t(`networks.check.found.${f.code}`, { about: f.about, detail: f.detail })}
                        {i18n.exists(hint) && <p className="dialog-muted">{t(hint)}</p>}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
    </Dialog>
  );
}
