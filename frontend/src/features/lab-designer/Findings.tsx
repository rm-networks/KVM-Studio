import { CircleCheck, CircleX, Info, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { LabFinding } from "../../api/client";

const ICONS = { ok: CircleCheck, info: Info, warn: TriangleAlert, fail: CircleX };

/** The networks without DHCP on a single line: a lab often has several, on purpose. */
function together(found: LabFinding[]): LabFinding[] {
  const [first, ...others] = found.filter((f) => f.code === "no_dhcp");
  if (!first) return found;
  const about = [first, ...others].map((f) => f.about).join(", ");
  return found.filter((f) => !others.includes(f)).map((f) => (f === first ? { ...f, about } : f));
}

/** What the check of the lab found: the worst first. */
export function Findings({ found }: { found: LabFinding[] }) {
  const { t } = useTranslation();
  return (
    <ul className="lab-findings" aria-label={t("labs.checkTitle")}>
      {together(found).map(({ status, code, about, detail }) => {
        const Icon = ICONS[status];
        return (
          <li key={`${code} ${about} ${detail}`} className={`lab-finding-${status}`}>
            <Icon aria-hidden />
            <span>
              {t(`labs.check.${code}`, { about, detail })}
              {status !== "ok" && <span className="muted"> {t(`labs.checkHint.${code}`)}</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
