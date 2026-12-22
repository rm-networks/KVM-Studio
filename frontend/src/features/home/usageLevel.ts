export type UsageLevel = "ok" | "warn" | "high";

/** Green under 80 %, orange up to 95 %, red above. */
export function usageLevel(percent: number): UsageLevel {
  if (percent < 80) return "ok";
  return percent <= 95 ? "warn" : "high";
}
