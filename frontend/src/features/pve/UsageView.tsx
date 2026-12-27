import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Cpu, Database, HardDrive, Memory } from "../../icons";
import type { HostSummary } from "../../api/client";
import { Meter } from "../../components/Meter";
import { useCoresOf } from "../../components/useCoresOf";
import { formatUse } from "../../i18n/units";

/** How busy a host is, and what it is: a server, or the computer of another KVM Studio. */
export function UsageView({
  name,
  usage,
  version,
  onStorage,
  children,
}: {
  name: string;
  usage: HostSummary;
  version: string;
  /** Shows what is on a storage. */
  onStorage?: (storage: string) => void;
  /** More rows under those every host has. */
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const cores = useCoresOf();
  const hours = Math.floor(usage.uptime / 3600);
  return (
    <>
      <section className="usage" aria-label={name}>
        <Meter
          icon={Cpu}
          label={t("home.cpu")}
          percent={usage.cpu_percent}
          {...cores(usage.cpu_cores, usage.cpus)}
        />
        <Meter
          icon={Memory}
          label={t("home.memory")}
          percent={(100 * usage.memory_used) / usage.memory_total}
          detail={formatUse(usage.memory_used, usage.memory_total)}
        />
        {usage.disk_total > 0 && (
          <Meter
            icon={HardDrive}
            label={t("pve.systemDisk")}
            percent={(100 * usage.disk_used) / usage.disk_total}
            detail={formatUse(usage.disk_used, usage.disk_total)}
          />
        )}
      </section>
      <section className="usage" aria-label={t("pve.storages")}>
        <h2 className="usage-title">{t("pve.storages")}</h2>
        {usage.storages.map((s) => (
          <Meter
            key={s.name}
            icon={Database}
            label={s.name}
            percent={s.total ? (100 * s.used) / s.total : 0}
            detail={formatUse(s.used, s.total)}
            onOpen={onStorage && (() => onStorage(s.name))}
          />
        ))}
      </section>
      <table className="facts">
        <tbody>
          <tr>
            <td>{t("pve.version")}</td>
            <td>{version}</td>
          </tr>
          <tr>
            <td>{t("pve.cpuModel")}</td>
            <td>{usage.cpu_model}</td>
          </tr>
          <tr>
            <td>{t("pve.uptime")}</td>
            <td>
              {t("pve.uptimeValue", {
                days: Math.floor(hours / 24),
                hours: hours % 24,
                minutes: Math.floor(usage.uptime / 60) % 60,
              })}
            </td>
          </tr>
          {children}
        </tbody>
      </table>
    </>
  );
}
