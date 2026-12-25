import { useState } from "react";
import { useTranslation } from "react-i18next";

import { STOP_CODES, findStopCode } from "./stopCodes";

/** The meaning of a stop code, in words, with what to do about it. */
export function StopCode({ code }: { code: string }) {
  const { t, i18n } = useTranslation();
  const key = `diagnostics.stop.${code}`;
  return <p className="dialog-muted">{t(i18n.exists(key) ? key : "diagnostics.stop.unknown")}</p>;
}

/** For a Windows that restarts on a blue screen without end: its agent cannot be asked. */
export function BlueScreenHelp() {
  const { t } = useTranslation();
  const [typed, setTyped] = useState("");
  const code = findStopCode(typed);
  return (
    <details className="diagnostics-stop">
      <summary>{t("diagnostics.lookup.title")}</summary>
      <label>
        {t("diagnostics.lookup.label")}{" "}
        <input
          type="text"
          value={typed}
          maxLength={60}
          placeholder={STOP_CODES["0x0000007b"]}
          onChange={(e) => setTyped(e.target.value)}
        />
      </label>
      {code && (
        <div aria-live="polite">
          <strong>
            {STOP_CODES[code]} ({code})
          </strong>
          <StopCode code={code} />
        </div>
      )}
      {!code && typed.trim().length > 3 && (
        <p className="dialog-muted">{t("diagnostics.stop.unknown")}</p>
      )}
    </details>
  );
}
