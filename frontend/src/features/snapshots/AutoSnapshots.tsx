import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type AutoSnapshots as Choice } from "../../api/client";
import { useNotifier } from "../../components/notifier";

const PERIODS = ["hour", "day", "week"] as const;

/** Snapshots taken by themselves while the VM runs: how often, how many are kept. */
export function AutoSnapshots({ uuid }: { uuid: string }) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [choice, setChoice] = useState<Choice | null>(null);

  useEffect(() => {
    let gone = false;
    api.autoSnapshots(uuid).then(
      (found) => !gone && setChoice(found),
      () => undefined, // a guest of LAN sharing, or a VM removed meanwhile
    );
    return () => {
      gone = true;
    };
  }, [uuid]);

  if (!choice) return null;
  const change = (next: Choice) => {
    const before = choice;
    setChoice(next);
    api.setAutoSnapshots(uuid, next).catch((err: unknown) => {
      setChoice(before);
      notifyError(t("snapshots.auto"), err);
    });
  };
  return (
    <fieldset className="group snap-auto">
      <legend>{t("snapshots.auto")}</legend>
      <div className="snap-auto-row">
        <select
          aria-label={t("snapshots.autoEvery")}
          value={choice.every ?? ""}
          onChange={(e) =>
            change({ ...choice, every: (e.target.value || null) as Choice["every"] })
          }
        >
          <option value="">{t("snapshots.every.never")}</option>
          {PERIODS.map((p) => (
            <option key={p} value={p}>
              {t(`snapshots.every.${p}`)}
            </option>
          ))}
        </select>
        {choice.every && (
          <label>
            {t("snapshots.autoKeep")}{" "}
            <select
              value={choice.keep}
              onChange={(e) => change({ ...choice, keep: Number(e.target.value) })}
            >
              {[...new Set([1, 2, 3, 5, 7, 10, 14, 24, choice.keep])]
                .sort((a, b) => a - b)
                .map((n) => (
                  <option key={n}>{n}</option>
                ))}
            </select>
          </label>
        )}
      </div>
      {choice.every && <p className="muted">{t("snapshots.autoHint")}</p>}
    </fieldset>
  );
}
