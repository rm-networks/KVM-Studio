import { type CSSProperties, useId } from "react";
import { useTranslation } from "react-i18next";

import "./MemoryField.css";
import { MEMORY_MIN, MEMORY_STEP, memoryStops, namedStops, nearestStop } from "./memorySizes";

interface Props {
  value: number;
  onChange: (mib: number) => void;
  hostMib?: number;
  /** Read out by screen readers as the name of the slider. */
  label: string;
}

/**
 * Memory picker: a slider that stops on the usual sizes, and a field for an
 * exact one. The slider carries the common choices, the field the rest.
 */
export function MemoryField({ value, onChange, hostMib, label }: Props) {
  const { t } = useTranslation();
  const fieldId = useId();
  const stops = memoryStops(value, hostMib);
  const named = new Set(namedStops(stops));
  const index = nearestStop(stops, value);
  const last = stops.length - 1;
  const place = (i: number) => (last === 0 ? 0 : (i / last) * 100);
  const size = (mib: number) =>
    mib >= 1024 && mib % 1024 === 0
      ? `${mib / 1024} ${t("units.gibShort")}`
      : `${mib} ${t("units.mibShort")}`;

  return (
    <div className="memory-field">
      <div className="memory-track">
        <input
          type="range"
          className="memory-range"
          min={0}
          max={last}
          step={1}
          value={index}
          style={{ "--memory-filled": `${place(index)}%` } as CSSProperties}
          aria-label={label}
          aria-valuetext={size(value)}
          onChange={(e) => {
            const picked = stops[Number(e.target.value)];
            if (picked !== undefined) onChange(picked);
          }}
        />
        <div className="memory-ticks" aria-hidden>
          {stops.map((mib, i) => (
            <span
              key={mib}
              className={named.has(i) ? "memory-tick memory-tick-named" : "memory-tick"}
              style={{ left: `${place(i)}%` }}
              title={size(mib)}
            >
              {named.has(i) && (
                <span
                  className={`memory-tick-label${i === 0 ? " start" : i === last ? " end" : ""}`}
                >
                  {size(mib)}
                </span>
              )}
            </span>
          ))}
        </div>
      </div>
      <span className="memory-exact">
        <input
          id={fieldId}
          type="number"
          min={MEMORY_MIN}
          step={MEMORY_STEP}
          max={hostMib}
          value={value}
          aria-label={t("settings.memoryExact")}
          title={t("settings.memoryExact")}
          onChange={(e) => onChange(Number(e.target.value))}
        />
        <label htmlFor={fieldId}>{t("units.mibShort")}</label>
      </span>
    </div>
  );
}
