import { type CSSProperties, type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import "./MemoryField.css";
import {
  MEMORY_MIN,
  MEMORY_STEP,
  memoryScale,
  namedStops,
  placeOf,
  sizeAt,
  stepFrom,
} from "./memorySizes";

interface Props {
  value: number;
  onChange: (mib: number) => void;
  hostMib?: number;
  /** Read out by screen readers as the name of the slider. */
  label: string;
}

/** Positions the slider input can take: fine enough for a free size. */
const RESOLUTION = 1000;

/** Width of the ticks row before it is measured, and in tests. */
const DEFAULT_TRACK_PX = 320;

/** Font size of the names, from --font-size-small. */
const LABEL_FONT_PX = 12;

/** Width of a name, from the usual widths of the characters of a sans-serif face. */
function textWidth(text: string): number {
  let em = 0;
  for (const ch of text) {
    if (ch === " " || "iljtfrI".includes(ch)) em += 0.3;
    else if (/[0-9]/.test(ch)) em += 0.58;
    else if (ch === ch.toUpperCase()) em += 0.8;
    else em += 0.55;
  }
  return em * LABEL_FONT_PX;
}

/**
 * Memory picker: a slider that snaps to the usual sizes and stops anywhere in
 * between, and a field for an exact size.
 */
export function MemoryField({ value, onChange, hostMib, label }: Props) {
  const { t } = useTranslation();
  const fieldId = useId();
  const ticks = useRef<HTMLDivElement>(null);
  const [trackPx, setTrackPx] = useState(DEFAULT_TRACK_PX);

  useEffect(() => {
    const row = ticks.current;
    if (!row || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => {
      if (row.clientWidth > 0) setTrackPx(row.clientWidth);
    });
    watch.observe(row);
    return () => watch.disconnect();
  }, []);

  const scale = memoryScale(value, hostMib);
  const size = (mib: number) =>
    mib >= 1024 && mib % 1024 === 0
      ? `${mib / 1024} ${t("units.gibShort")}`
      : `${mib} ${t("units.mibShort")}`;
  const named = new Set(namedStops(scale, trackPx, (mib) => textWidth(size(mib))));
  const filled = `${placeOf(scale, value) * 100}%`;

  // The arrow keys go from one usual size to the next; the field takes the rest.
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    const moves: Record<string, () => number> = {
      ArrowLeft: () => stepFrom(scale, value, -1),
      ArrowDown: () => stepFrom(scale, value, -1),
      PageDown: () => stepFrom(scale, value, -1),
      ArrowRight: () => stepFrom(scale, value, 1),
      ArrowUp: () => stepFrom(scale, value, 1),
      PageUp: () => stepFrom(scale, value, 1),
      Home: () => scale.min,
      End: () => scale.max,
    };
    const move = moves[e.key];
    if (!move) return;
    e.preventDefault();
    onChange(move());
  };

  return (
    <div className="memory-field">
      <div className="memory-track">
        <input
          type="range"
          className="memory-range"
          min={0}
          max={RESOLUTION}
          step={1}
          value={Math.round(placeOf(scale, value) * RESOLUTION)}
          style={{ "--memory-filled": filled } as CSSProperties}
          aria-label={label}
          aria-valuetext={size(value)}
          onKeyDown={onKey}
          onChange={(e) => onChange(sizeAt(scale, Number(e.target.value) / RESOLUTION))}
        />
        <div className="memory-ticks" ref={ticks} aria-hidden>
          {scale.stops.map((mib) => (
            <span
              key={mib}
              className={named.has(mib) ? "memory-tick memory-tick-named" : "memory-tick"}
              style={{ left: `${placeOf(scale, mib) * 100}%` }}
              title={size(mib)}
            >
              {named.has(mib) && <span className="memory-tick-label">{size(mib)}</span>}
            </span>
          ))}
        </div>
      </div>
      <span className="memory-exact">
        <label htmlFor={fieldId}>{t("settings.memoryExact")}</label>
        <input
          id={fieldId}
          type="number"
          min={MEMORY_MIN}
          step={MEMORY_STEP}
          value={value}
          onChange={(e) => onChange(Number(e.target.value))}
        />
        <span>{t("units.mibShort")}</span>
      </span>
    </div>
  );
}
