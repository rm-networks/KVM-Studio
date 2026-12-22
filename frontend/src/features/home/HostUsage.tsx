import { Cpu, HardDrive, MemoryStick, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type HostUsage as Usage } from "../../api/client";
import { usageLevel } from "./usageLevel";
import "./HostUsage.css";

const REFRESH_MS = 3000;
const GIB = 1024 ** 3;

function Meter({
  icon: Icon,
  label,
  percent,
  detail,
}: {
  icon: LucideIcon;
  label: string;
  percent: number;
  detail?: string;
}) {
  const { t } = useTranslation();
  const value = Math.round(percent);
  return (
    <div className="usage-row">
      <span className="usage-label">
        <Icon aria-hidden />
        {label}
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
      <span className="usage-detail">{detail}</span>
    </div>
  );
}

/** Processors, memory and disk of the host, read again while Home is in sight. */
export function HostUsage() {
  const { t, i18n } = useTranslation();
  const inGib = (bytes: number) =>
    (bytes / GIB).toLocaleString(i18n.language, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    });
  const [usage, setUsage] = useState<Usage | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = async () => {
      if (document.visibilityState !== "hidden") {
        const found = await api.hostUsage().catch(() => null);
        if (cancelled) return;
        setUsage(found);
      }
      timer = setTimeout(() => void read(), REFRESH_MS);
    };
    void read();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, []);

  if (!usage) return null;
  const size = (used: number, total: number) =>
    t("home.usedOf", {
      used: inGib(used),
      total: inGib(total),
    });
  return (
    <section className="usage" aria-label={t("home.host")}>
      <h2 className="usage-title">{t("home.host")}</h2>
      <Meter icon={Cpu} label={t("home.cpu")} percent={usage.cpu_percent} />
      <Meter
        icon={MemoryStick}
        label={t("home.memory")}
        percent={(100 * usage.memory_used) / usage.memory_total}
        detail={size(usage.memory_used, usage.memory_total)}
      />
      <Meter
        icon={HardDrive}
        label={t("home.disk")}
        percent={(100 * usage.disk_used) / usage.disk_total}
        detail={size(usage.disk_used, usage.disk_total)}
      />
    </section>
  );
}
