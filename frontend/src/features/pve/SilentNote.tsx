import { useTranslation } from "react-i18next";

/** Under a computer that does not answer: the states shown are those of then. */
export function SilentNote({ since }: { since: number | null }) {
  const { t, i18n } = useTranslation();
  const time =
    since &&
    new Date(since).toLocaleTimeString(i18n.language, { hour: "2-digit", minute: "2-digit" });
  return (
    <p className="tree-empty">{time ? t("pve.silentSince", { time }) : t("pve.silentRetry")}</p>
  );
}
