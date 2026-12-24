import { useTranslation } from "react-i18next";

import type { ApiError } from "../api/client";
import { saysWhy } from "./errorText";

/** What failed, and why: in our words when the cause is known, else in those it came with. */
export function ErrorReason({ error }: { error: ApiError }) {
  const { t, i18n } = useTranslation();
  if (!error.detail) return null;
  if (!saysWhy(error.code, i18n.exists(`errors.${error.code}`)) && error.detail.length <= 300)
    return <p className="error-reason">{error.detail}</p>;
  return (
    <details>
      <summary>{t("errors.details")}</summary>
      <pre>{error.detail}</pre>
    </details>
  );
}
