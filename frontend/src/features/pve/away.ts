import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";

import { useNotifier } from "../../components/notifier";

/** Computers that stopped answering, and when they last did (null: never yet). */
export type Away = ReadonlyMap<string, number | null>;

/**
 * Follows whether each computer answers. A silence is said once, and so is its
 * end: the list keeps asking by itself meanwhile.
 */
export function useAway() {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const [away, setAway] = useState<Away>(new Map());
  const [seen] = useState(() => new Map<string, number>());
  const [silent] = useState(() => new Set<string>());

  const answered = useCallback(
    (id: string, host: string) => {
      seen.set(id, Date.now());
      if (!silent.delete(id)) return;
      setAway((all) => new Map([...all].filter(([key]) => key !== id)));
      notify(t("pve.answersAgain", { host }));
    },
    [notify, seen, silent, t],
  );
  const failed = useCallback(
    (id: string, host: string, err: unknown) => {
      if (silent.has(id)) return;
      silent.add(id);
      setAway((all) => new Map(all).set(id, seen.get(id) ?? null));
      notifyError(host, err);
    },
    [notifyError, seen, silent],
  );
  /** Signed in again or gone: what was said about it no longer holds. */
  const reset = useCallback(
    (id: string) => {
      silent.delete(id);
      setAway((all) => new Map([...all].filter(([key]) => key !== id)));
    },
    [silent],
  );
  return { away, answered, failed, reset };
}
