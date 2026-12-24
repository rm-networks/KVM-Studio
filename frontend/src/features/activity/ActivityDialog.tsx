import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { type ActivityEntry, ApiError, api } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useTasks } from "../../components/taskContext";
import { progressText } from "./progress";
import "./ActivityDialog.css";

const REFRESH_MS = 5000;

/** Help > Activity: the operations under way, and what was done before. */
export function ActivityDialog({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const { tasks, cancel } = useTasks();
  const [entries, setEntries] = useState<ActivityEntry[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [failedOnly, setFailedOnly] = useState(false);
  const running = tasks.length;

  // Read again when an operation ends, and from time to time for the guests.
  useEffect(() => {
    let gone = false;
    const read = () =>
      api.activity().then(
        (list) => {
          if (gone) return;
          setEntries(list);
          setError(null);
        },
        (err: unknown) =>
          !gone && setError(err instanceof ApiError ? err : new ApiError(0, "http.error", "")),
      );
    void read();
    const timer = setInterval(() => void read(), REFRESH_MS);
    return () => {
      gone = true;
      clearInterval(timer);
    };
  }, [running]);

  const action = (entry: ActivityEntry) => {
    const name = t(`activity.kind.${entry.kind}`);
    if (!entry.detail) return name;
    const detail =
      entry.kind === "vm.power" || entry.kind === "vm.stop_all"
        ? t(`power.${entry.detail}`, { defaultValue: entry.detail })
        : entry.detail;
    return t("activity.withDetail", { name, detail });
  };
  const shown = entries?.filter((entry) => !failedOnly || entry.error !== null);

  return (
    <Dialog
      open
      width={860}
      onOpenChange={(open) => !open && onClose()}
      title={t("activity.title")}
      buttons={
        <button type="button" className="button button-primary" onClick={onClose}>
          {t("about.close")}
        </button>
      }
    >
      {running > 0 && (
        <section className="activity-running" aria-label={t("activity.running")}>
          {tasks.map(({ info, label, cancelling }) => {
            const known = info.progress > 0;
            const percent = Math.round(info.progress * 100);
            const here = t("activity.thisComputer");
            return (
              <div key={info.id} className="activity-task">
                <div className="activity-task-text">
                  <strong>{label}</strong>
                  {(info.source || info.destination) && (
                    <span className="muted">
                      {t("activity.route", {
                        from: info.source || here,
                        to: info.destination || here,
                      })}
                    </span>
                  )}
                  <span className="muted">
                    {cancelling ? t("activity.cancelling") : progressText(info, t)}
                  </span>
                </div>
                {known && <span className="activity-percent">{percent} %</span>}
                <span
                  className={known ? "statusbar-meter" : "statusbar-meter statusbar-meter-busy"}
                  role="progressbar"
                  aria-label={label}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={known ? percent : undefined}
                >
                  <span style={known ? { width: `${info.progress * 100}%` } : undefined} />
                </span>
                <button
                  type="button"
                  className="button"
                  disabled={cancelling}
                  onClick={() => cancel(info.id)}
                >
                  {t("common.cancel")}
                </button>
              </div>
            );
          })}
        </section>
      )}
      {error && <ErrorMessage error={error} />}
      <label className="check">
        <input
          type="checkbox"
          checked={failedOnly}
          onChange={(e) => setFailedOnly(e.target.checked)}
        />
        {t("activity.failedOnly")}
      </label>
      <div className="activity-log">
        <table className="table">
          <thead>
            <tr>
              <th>{t("activity.when")}</th>
              <th>{t("activity.action")}</th>
              <th>{t("activity.target")}</th>
              <th>{t("activity.who")}</th>
              <th>{t("activity.result")}</th>
            </tr>
          </thead>
          <tbody>
            {shown?.map((entry, i) => (
              <tr key={`${entry.time}-${i}`}>
                <td>
                  {new Date(entry.time * 1000).toLocaleString(i18n.language, {
                    dateStyle: "short",
                    timeStyle: "medium",
                  })}
                </td>
                <td>{action(entry)}</td>
                <td className="activity-target">{entry.target}</td>
                <td>
                  {entry.who === "owner"
                    ? t("activity.owner")
                    : entry.who === "auto"
                      ? t("activity.auto")
                      : entry.who}
                </td>
                <td>
                  {entry.error === null ? (
                    t("activity.done")
                  ) : (
                    <span className="field-error">
                      {t(`errors.${entry.error}`, { defaultValue: entry.error })}
                      {entry.message && <span className="activity-message">{entry.message}</span>}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown?.length === 0 && <p className="muted">{t("activity.empty")}</p>}
      </div>
      <p className="muted">{t("activity.hint")}</p>
    </Dialog>
  );
}
