import { useCallback } from "react";
import { useTranslation } from "react-i18next";

/** Refusals whose text gives the cause, whatever their name ends with. */
const EXPLAINED = new Set([
  "disk.hotplug_refused",
  "disk.unplug_refused",
  "peer.login_failed",
  "pve.login_failed",
  "libvirt.auth_failed",
]);

/** Whether the text of an error tells the cause; else only the original message does. */
export function saysWhy(code: string, known: boolean): boolean {
  return known && (EXPLAINED.has(code) || !/(failed|error|refused|invalid_state)$/.test(code));
}

export function useErrorText(): (code: string) => string {
  const { t } = useTranslation();
  return useCallback((code) => t(`errors.${code}`, { defaultValue: t("errors.http.error") }), [t]);
}
