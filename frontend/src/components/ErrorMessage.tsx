import { useTranslation } from "react-i18next";

import { Problem } from "../icons";
import type { ApiError } from "../api/client";
import { ErrorReason } from "./ErrorReason";
import { useErrorText } from "./errorText";
import "./ErrorMessage.css";

interface Props {
  error: ApiError;
  onRetry?: () => void;
  /** Opens what repairs it. */
  onRepair?: () => void;
  /** Installs the driver it asks for. */
  onDriver?: { name: string; busy: boolean; install: () => void };
}

export function ErrorMessage({ error, onRetry, onRepair, onDriver }: Props) {
  const { t } = useTranslation();
  const text = useErrorText();

  return (
    <div className="error-message" role="alert">
      <div className="error-message-head">
        <Problem aria-hidden />
        <span>{text(error.code)}</span>
      </div>
      <ErrorReason error={error} />
      {onDriver && (
        <>
          <p>{t("drivers.hint")}</p>
          <button
            type="button"
            className="button error-message-retry"
            disabled={onDriver.busy}
            onClick={onDriver.install}
          >
            {t("drivers.install", { name: onDriver.name })}
          </button>
        </>
      )}
      {onRepair && (
        <button type="button" className="button error-message-retry" onClick={onRepair}>
          {t("errors.repair")}
        </button>
      )}
      {onRetry && (
        <button type="button" className="button error-message-retry" onClick={onRetry}>
          {t("errors.retry")}
        </button>
      )}
    </div>
  );
}
