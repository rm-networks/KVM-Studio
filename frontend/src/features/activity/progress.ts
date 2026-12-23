import type { TFunction } from "i18next";

import type { TaskInfo } from "../../api/client";
import { formatSize } from "../iso-picker/isoTree";

/** Seconds as a person says them: rounded, more finely as the end comes. */
export function timeLeft(seconds: number, t: TFunction): string {
  if (seconds < 60)
    return t("activity.seconds", { count: Math.max(5, Math.ceil(seconds / 5) * 5) });
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return t("activity.minutes", { count: minutes });
  return t("activity.hours", { hours: Math.floor(minutes / 60), minutes: minutes % 60 });
}

/** "Sending: 1.2 GB of 4.0 GB, 85 MB/s, 33 s left", with what is known of it. */
export function progressText(info: TaskInfo, t: TFunction): string {
  const units: [string, string, string] = [t("units.mb"), t("units.gb"), t("units.kb")];
  const size = (bytes: number) => formatSize(bytes, units);
  const parts: string[] = [];
  const { done_bytes: done, total_bytes: total, speed, seconds_left: left } = info;
  if (typeof done === "number")
    parts.push(
      typeof total === "number" && total > 0
        ? t("activity.of", { done: size(done), total: size(total) })
        : size(done),
    );
  if (speed) parts.push(t("activity.speed", { size: size(speed) }));
  if (typeof left === "number") parts.push(t("activity.left", { time: timeLeft(left, t) }));
  const phase = info.phase ? t(`activity.phase.${info.phase}`) : "";
  if (parts.length === 0) return phase;
  return phase ? t("activity.phaseWith", { phase, rest: parts.join(", ") }) : parts.join(", ");
}
