import { Cpu, HardDrive, MemoryStick } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type HostUsage as Usage } from "../../api/client";
import { Meter } from "../../components/Meter";
import { useSizeOf } from "../../components/useSizeOf";

const REFRESH_MS = 3000;

/** Processors, memory and disk of the host, read again while Home is in sight. */
export function HostUsage() {
  const { t } = useTranslation();
  const size = useSizeOf();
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
