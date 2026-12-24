import i18n from ".";
import en from "./en.json";
import fr from "./fr.json";

const UNITS = ["kb", "mb", "gb", "tb"] as const;

export const GIB = 1024 ** 3;

/** "GB" or "GiB": a preference that changes the name of the units, never the count (1024). */
export type SizeUnits = "gb" | "gib";

// Copies: i18next writes into the catalogs it was given.
const NAMES = {
  en: { gb: { ...en.units }, gib: en.binaryUnits },
  fr: { gb: { ...fr.units }, gib: fr.binaryUnits },
};

/** Name the units as the preference says, in the texts too ("$t(units.gb)"). */
export function nameUnits(units: SizeUnits): void {
  for (const [language, names] of Object.entries(NAMES))
    i18n.addResourceBundle(language, "translation", { units: names[units] }, true, true);
}

function unitOf(bytes: number): number {
  // What would be shown as "1,024 MB" is 1 GB.
  let unit = 0;
  while (unit < 3 && Math.round(bytes / 1024 ** (unit + 1)) >= 1024) unit += 1;
  return unit;
}

function amount(bytes: number, unit: number): string {
  return (bytes / 1024 ** (unit + 1)).toLocaleString(i18n.language, {
    maximumFractionDigits: unit > 1 ? 1 : 0,
  });
}

/** "700 MB", "1.5 GB", "11.3 TB": every size of the interface, in the chosen units. */
export function formatSize(bytes: number): string {
  const unit = unitOf(bytes);
  // A file of a few bytes is not empty.
  const shown = bytes > 0 ? Math.max(bytes, 1024) : 0;
  return `${amount(shown, unit)} ${i18n.t(`units.${UNITS[unit]}`)}`;
}

/** The memory of a VM, given in MiB: "8 GB", and "2100 MB" rather than "2.1 GB". */
export function formatMemory(mib: number): string {
  return mib >= 1024 && mib % 512 === 0
    ? formatSize(mib * 1024 ** 2)
    : `${mib} ${i18n.t("units.mb")}`;
}

/** "3.2 of 16 GB", or "202.6 GB of 11.3 TB". */
export function formatUse(used: number, total: number): string {
  const unit = unitOf(total);
  return i18n.t("home.usedOf", {
    used: unitOf(used) === unit ? amount(used, unit) : formatSize(used),
    total: formatSize(total),
  });
}
