import { useTranslation } from "react-i18next";

import type { ConsoleHandle } from "./consoleRegistry";

/** The lock keys of the guest, while the keyboard goes to it; nothing when they are not known. */
export function LockKeys({ vmConsole }: { vmConsole: ConsoleHandle | null }) {
  const { t } = useTranslation();
  if (!vmConsole?.grabbed || !vmConsole.locks) return null;
  const { caps, num } = vmConsole.locks;
  const state = (on: boolean) => t(on ? "status.lockOn" : "status.lockOff");
  return (
    <span
      className="lock-keys"
      title={t("status.locks", { caps: state(caps), num: state(num) })}
      role="status"
    >
      <span data-on={caps}>{t("status.capsLock")}</span>
      <span data-on={num}>{t("status.numLock")}</span>
    </span>
  );
}
