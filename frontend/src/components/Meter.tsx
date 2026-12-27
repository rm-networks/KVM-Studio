import { useTranslation } from "react-i18next";

import type { Icon } from "../icons";
import { usageLevel } from "./usageLevel";
import "./Meter.css";

interface Props {
  icon: Icon;
  label: string;
  percent: number;
  detail?: string;
  /** The detail in full, when it is short for something. */
  detailTitle?: string;
  /** Makes its name a link to more about it. */
  onOpen?: () => void;
}

/** How full something is: a name, a bar, a percentage, a size. */
export function Meter({ icon: Icon, label, percent, detail, detailTitle, onOpen }: Props) {
  const { t } = useTranslation();
  const value = Math.round(percent) || 0;
  return (
    <div className="usage-row">
      <span className="usage-label" title={label}>
        <Icon aria-hidden />
        {onOpen ? (
          <button type="button" className="link-button" onClick={onOpen}>
            {label}
          </button>
        ) : (
          <span>{label}</span>
        )}
      </span>
      <div
        className={`usage-bar usage-${usageLevel(value)}`}
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
      >
        <span style={{ width: `${Math.min(100, value)}%` }} />
      </div>
      <span className="usage-value">{t("home.percent", { value })}</span>
      <span className="usage-detail" title={detailTitle}>
        {detail}
      </span>
    </div>
  );
}
