import { ArrowDown, ArrowUp, Cpu, HardDrive, MemoryStick, Network } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type HostUsage as Usage } from "../../api/client";
import { Meter } from "../../components/Meter";
import { useCoresOf } from "../../components/useCoresOf";
import { useSizeOf } from "../../components/useSizeOf";
import { formatSize } from "../iso-picker/isoTree";

const REFRESH_MS = 3000;

/** Processors, memory, disk and network of the host, read again while Home is in sight. */
export function HostUsage() {
  const { t } = useTranslation();
  const size = useSizeOf();
  const cores = useCoresOf();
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
  const { processor, network } = usage;
  const rate = (bytes: number) =>
    t("activity.speed", {
      size:
        bytes < 1024
          ? `0 ${t("units.kb")}`
          : formatSize(bytes, [t("units.mb"), t("units.gb"), t("units.kb")]),
    });
  return (
    <section className="usage" aria-label={t("home.host")}>
      <h2 className="usage-title">
        {t("home.host")}
        {processor.model && <span className="usage-model">{processor.model}</span>}
      </h2>
      <Meter
        icon={Cpu}
        label={t("home.cpu")}
        percent={usage.cpu_percent}
        {...cores(processor.cores, processor.threads)}
      />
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
      {network && (
        <div className="usage-row">
          <span className="usage-label">
            <Network aria-hidden />
            <span>{t("home.network")}</span>
          </span>
          <span className="usage-rates">
            <span title={t("home.received")}>
              <ArrowDown role="img" aria-label={t("home.received")} />
              {rate(network[0])}
            </span>
            <span title={t("home.sent")}>
              <ArrowUp role="img" aria-label={t("home.sent")} />
              {rate(network[1])}
            </span>
          </span>
        </div>
      )}
    </section>
  );
}
