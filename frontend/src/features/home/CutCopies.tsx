import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type CutCopy } from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useNotifier } from "../../components/notifier";
import { useTasks } from "../../components/taskContext";

/** Copies cut by the end of the application or the loss of a server, to take up or give up. */
export function CutCopies() {
  const { t, i18n } = useTranslation();
  const { notifyError } = useNotifier();
  const { tasks, track } = useTasks();
  const [copies, setCopies] = useState<CutCopy[]>([]);
  const [busy, setBusy] = useState(false);
  const [leaving, setLeaving] = useState<CutCopy | null>(null);

  const refresh = useCallback(() => {
    api.cutCopies().then(
      (found) => setCopies(Array.isArray(found) ? found : []),
      () => undefined,
    );
  }, []);
  // A copy that fails may join them.
  const running = tasks.length;
  useEffect(refresh, [refresh, running]);

  const resume = (copy: CutCopy) => {
    setBusy(true);
    const name = copy.target;
    api
      .resumeCopy(copy)
      .then(
        (task) => track(task, t("cutCopies.task", { name }), t("cutCopies.done", { name })),
        (err: unknown) => notifyError(t("cutCopies.task", { name }), err),
      )
      .finally(() => {
        setBusy(false);
        refresh();
      });
  };
  if (copies.length === 0) return null;
  return (
    <section className="home-copies" aria-label={t("cutCopies.title")}>
      <h2>{t("cutCopies.title")}</h2>
      <p className="muted">{t("cutCopies.intro")}</p>
      <ul>
        {copies.map((copy) => (
          <li key={copy.id}>
            <div>
              <strong>{copy.target}</strong>
              <span className="muted">
                {t(`cutCopies.kind.${copy.kind}`)},{" "}
                {new Date(copy.since * 1000).toLocaleString(i18n.language, {
                  dateStyle: "short",
                  timeStyle: "short",
                })}
              </span>
              {copy.again && <span className="muted">{t("cutCopies.again")}</span>}
            </div>
            <button type="button" className="button" disabled={busy} onClick={() => resume(copy)}>
              {t("cutCopies.resume")}
            </button>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => setLeaving(copy)}
            >
              {t("cutCopies.giveUp")}
            </button>
          </li>
        ))}
      </ul>
      {leaving && (
        <ConfirmDialog
          title={t("cutCopies.giveUpTitle", { name: leaving.target })}
          confirmLabel={t("cutCopies.giveUpAction")}
          onConfirm={() => api.giveUpCopy(leaving.id).finally(refresh)}
          onClose={() => setLeaving(null)}
        >
          {t(leaving.kind === "guest_files" ? "cutCopies.giveUpFiles" : "cutCopies.giveUpText")}
        </ConfirmDialog>
      )}
    </section>
  );
}
