import { Lock } from "lucide-react";
import { useTranslation } from "react-i18next";

/** Says that a VM is being cloned, backed up...: it has to wait. */
export function LockMark({ lock }: { lock: string }) {
  const { t } = useTranslation();
  if (!lock) return null;
  const label = t("lock.label", { reason: t(`lock.${lock}`, { defaultValue: lock }) });
  return (
    <span className="lock-mark" role="img" aria-label={label} title={label}>
      <Lock aria-hidden />
    </span>
  );
}
