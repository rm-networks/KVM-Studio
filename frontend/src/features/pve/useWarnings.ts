import { useCallback } from "react";
import { useTranslation } from "react-i18next";

import type { TaskInfo } from "../../api/client";
import { useNotifier } from "../../components/notifier";

/** Says what a finished copy could not carry over (TPM, UEFI settings). */
export function useWarnings(): (name: string, end: TaskInfo) => void {
  const { t } = useTranslation();
  const { notify } = useNotifier();
  return useCallback(
    (name, end) => {
      const warnings = end.state === "done" ? end.result.warnings : null;
      if (!Array.isArray(warnings) || warnings.length === 0) return;
      notify(
        t("pve.warningsTitle", { name }),
        warnings.map((w) => t(`pve.warning.${String(w)}`)).join(" "),
      );
    },
    [notify, t],
  );
}
