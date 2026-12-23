import { useTranslation } from "react-i18next";

const GIB = 1024 ** 3;

/** "3.2 of 16.0 GiB", in the language of the interface. */
export function useSizeOf() {
  const { t, i18n } = useTranslation();
  const inGib = (bytes: number) =>
    (bytes / GIB).toLocaleString(i18n.language, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    });
  return (used: number, total: number) =>
    t("home.usedOf", { used: inGib(used), total: inGib(total) });
}
