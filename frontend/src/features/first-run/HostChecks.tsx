import { useTranslation } from "react-i18next";

import { Success, Problem, Warning } from "../../icons";
import type { SetupStatus } from "../../api/client";
import { DriverButton } from "../../components/DriverButton";
import "./FirstRunWizard.css";

const LEVEL_ICON = { ok: Success, warn: Warning, fail: Problem } as const;

/** What this computer has and lacks to run VMs. */
export function HostChecks({
  checks,
  onChange,
}: {
  checks: SetupStatus["checks"];
  /** Something was installed: to be looked at again. */
  onChange: () => void;
}) {
  const { t } = useTranslation();
  return (
    <ul className="checklist">
      {checks.map((c) => {
        const Icon = LEVEL_ICON[c.level];
        return (
          <li key={c.id} className={`checklist-${c.level}`}>
            <Icon aria-hidden />
            <span>
              {t(`firstRun.check.${c.id}.${c.level}`, { detail: c.detail })}
              {c.level !== "ok" && (
                <small>
                  {c.id === "kvm" && c.detail
                    ? t(`errors.kvm.${c.detail}`)
                    : t(`firstRun.check.${c.id}.hint`, { detail: c.detail })}
                </small>
              )}
              {c.id === "npcap" && c.level !== "ok" && (
                <DriverButton driver="npcap" onDone={onChange} />
              )}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
