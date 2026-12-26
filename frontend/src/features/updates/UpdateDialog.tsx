import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type ApiError, type UpdateState } from "../../api/client";
import { APP_NAME } from "../../brand";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { openLink } from "../../platform/links";
import { asError } from "../pve/useNode";

interface Props {
  known: UpdateState | null;
  onState: (state: UpdateState) => void;
  onClose: () => void;
}

/** Help > Check for Updates: what is new, and the update itself. */
export function UpdateDialog({ known, onState, onClose }: Props) {
  const { t, i18n } = useTranslation();
  const { track, tasks } = useTasks();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(true);

  useEffect(() => {
    // Asked again each time: this is what the person opened it for.
    api
      .checkUpdate()
      .then(onState, (err: unknown) => setError(asError(err)))
      .finally(() => setBusy(false));
  }, [onState]);

  const updating = tasks.some((task) => task.info.kind === "update") || (known?.running ?? false);
  const restart = known !== null && known.installed !== known.current;
  const install = () => {
    setError(null);
    setBusy(true);
    api
      .installUpdate()
      .then(
        (task) =>
          track(task, t("updates.task"), t("updates.taskDone"), () => {
            api.updateState().then(onState, () => undefined);
          }),
        (err: unknown) => setError(asError(err)),
      )
      .finally(() => setBusy(false));
  };

  let action = null;
  if (restart)
    action = (
      <button
        type="button"
        className="button button-primary"
        onClick={() => void api.restart().catch((err: unknown) => setError(asError(err)))}
      >
        {t("updates.restart", { app: APP_NAME })}
      </button>
    );
  else if (known?.newer)
    action =
      known.way === "page" ? (
        <button
          type="button"
          className="button button-primary"
          onClick={() => openLink(known.page)}
        >
          {t("updates.download")}
        </button>
      ) : (
        <button
          type="button"
          className="button button-primary"
          disabled={busy || updating}
          onClick={install}
        >
          {t(updating ? "updates.running" : "updates.install", { version: known.latest })}
        </button>
      );

  return (
    <Dialog
      open
      width={480}
      onOpenChange={(open) => !open && onClose()}
      title={t("updates.title")}
      extraButtons={
        known?.newer &&
        known.way !== "page" && (
          <button type="button" className="button" onClick={() => openLink(known.page)}>
            {t("updates.notes")}
          </button>
        )
      }
      buttons={
        <>
          {action}
          <button
            type="button"
            className={action ? "button" : "button button-primary"}
            onClick={onClose}
          >
            {t("common.close")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      {known && (
        <table className="facts">
          <tbody>
            <tr>
              <td>{t("updates.current")}</td>
              <td>{known.current}</td>
            </tr>
            <tr>
              <td>{t("updates.latest")}</td>
              <td>{busy && !updating ? t("updates.asking") : known.latest || "-"}</td>
            </tr>
          </tbody>
        </table>
      )}
      {restart && <p>{t("updates.restartHint", { version: known.installed })}</p>}
      {known && !busy && !error && !known.newer && !restart && <p>{t("updates.none")}</p>}
      {known?.newer && !restart && (
        <>
          <p>{t(`updates.way.${known.way}`)}</p>
          {known.command && (
            <>
              <p className="dialog-muted">{t("updates.terminal")}</p>
              <pre className="code-box">{known.command}</pre>
            </>
          )}
        </>
      )}
      {known && known.checked > 0 && (
        <p className="dialog-muted">
          {t("updates.checked", {
            date: new Date(known.checked * 1000).toLocaleString(i18n.language, {
              dateStyle: "medium",
              timeStyle: "short",
            }),
          })}
        </p>
      )}
    </Dialog>
  );
}
