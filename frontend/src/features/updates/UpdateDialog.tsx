import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type ApiError, type UpdateState } from "../../api/client";
import { APP_NAME } from "../../brand";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { openLink } from "../../platform/links";
import { asError } from "../pve/useNode";
import { CloseDialog } from "../session/CloseDialog";

interface Props {
  known: UpdateState | null;
  /** Opened by itself at the start: the project has just answered. */
  proposed?: boolean;
  onState: (state: UpdateState) => void;
  onClose: () => void;
}

/** The new version is in: KVM Studio starts again with it, unless it is busy. */
async function restartIfFree(state: UpdateState) {
  if (state.installed === state.current) return;
  const tasks = await api.tasks();
  if (!tasks.some((task) => task.state === "running")) await api.restart();
}

/** Help > Check for Updates: what is new, and the update itself. */
export function UpdateDialog({ known, proposed = false, onState, onClose }: Props) {
  const { t, i18n } = useTranslation();
  const { track, tasks } = useTasks();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(!proposed);
  // The VMs that run are asked about first, where the update replaces QEMU.
  const [closing, setClosing] = useState(false);

  useEffect(() => {
    if (proposed) return;
    // Asked again each time: this is what the person opened it for.
    api
      .checkUpdate()
      .then(onState, (err: unknown) => setError(asError(err)))
      .finally(() => setBusy(false));
  }, [onState, proposed]);

  const updating = tasks.some((task) => task.info.kind === "update") || (known?.running ?? false);
  const restart = known !== null && known.installed !== known.current;
  const install = () => {
    setClosing(false);
    setError(null);
    setBusy(true);
    api
      .installUpdate()
      .then(
        (task) =>
          track(task, t("updates.task"), t("updates.taskDone"), () => {
            api
              .updateState()
              .then((state) => {
                onState(state);
                return restartIfFree(state);
              })
              .catch(() => undefined);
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
          onClick={() => (known.way === "setup" ? setClosing(true) : install())}
        >
          {t(updating ? "updates.running" : "updates.install", { version: known.latest })}
        </button>
      );

  const skip = () => {
    api.skipUpdate().then(onState, () => undefined);
    onClose();
  };

  if (closing)
    return <CloseDialog reason="update" onProceed={install} onCancel={() => setClosing(false)} />;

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
          {proposed && !updating && !restart && (
            <button type="button" className="button" onClick={skip}>
              {t("updates.skip")}
            </button>
          )}
          <button
            type="button"
            className={action ? "button" : "button button-primary"}
            onClick={onClose}
          >
            {t(proposed && action ? "updates.later" : "common.close")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      {proposed && known && <p>{t("updates.proposed", { version: known.latest })}</p>}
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
          {known.security && (
            <p>
              <strong>{t("updates.security")}</strong>
            </p>
          )}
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
