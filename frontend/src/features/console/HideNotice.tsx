import { X } from "lucide-react";
import { useTranslation } from "react-i18next";

/** The cross of a bar over the console. */
export function HideNotice({ onHide }: { onHide: () => void }) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      className="icon-button console-banner-close"
      aria-label={t("console.hideNotice")}
      title={t("console.hideNotice")}
      onClick={onHide}
    >
      <X />
    </button>
  );
}
