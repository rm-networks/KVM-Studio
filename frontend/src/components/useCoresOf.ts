import { useTranslation } from "react-i18next";

/** What a VM is given: "4 cores, 8 threads". */
export function useCpuText() {
  const { t } = useTranslation();
  return (vcpus: number, threads: number) =>
    threads > 1
      ? t("cpu.coresAndThreads", { count: Math.floor(vcpus / threads), threads: vcpus })
      : t("cpu.coresOnly", { count: vcpus });
}

/** "8C/16T" and its long form; the threads alone, or nothing, when that is all we know. */
export function useCoresOf() {
  const { t } = useTranslation();
  return (cores: number | null, threads: number | null) => {
    if (!threads) return {};
    if (!cores) return { detail: t("pve.threads", { count: threads }) };
    const values = { cores, threads };
    return { detail: t("home.cores", values), detailTitle: t("home.coresTitle", values) };
  };
}
