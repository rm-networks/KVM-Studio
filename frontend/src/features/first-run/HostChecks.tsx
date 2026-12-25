import { CircleCheck, CircleX, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { SetupStatus } from "../../api/client";
import "./FirstRunWizard.css";

const LEVEL_ICON = { ok: CircleCheck, warn: TriangleAlert, fail: CircleX } as const;

/** What this computer has and lacks to run VMs. */
export function HostChecks({ checks }: { checks: SetupStatus["checks"] }) {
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
            </span>
          </li>
        );
      })}
    </ul>
  );
}
