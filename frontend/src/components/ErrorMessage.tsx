import { CircleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { ApiError } from "../api/client";
import { ErrorReason } from "./ErrorReason";
import { useErrorText } from "./errorText";
import "./ErrorMessage.css";

interface Props {
  error: ApiError;
  onRetry?: () => void;
}

export function ErrorMessage({ error, onRetry }: Props) {
  const { t } = useTranslation();
  const text = useErrorText();

  return (
    <div className="error-message" role="alert">
      <div className="error-message-head">
        <CircleAlert aria-hidden />
        <span>{text(error.code)}</span>
      </div>
      <ErrorReason error={error} />
      {onRetry && (
        <button type="button" className="button error-message-retry" onClick={onRetry}>
          {t("errors.retry")}
        </button>
      )}
    </div>
  );
}
