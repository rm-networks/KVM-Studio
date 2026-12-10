/** The memory sizes the picker offers, and how a size maps to a place on the slider. */

/** Smallest the field accepts, and the multiple libvirt wants. */
export const MEMORY_MIN = 256;
export const MEMORY_STEP = 4;

/** The usual sizes, where the handle snaps, from a small appliance to a workstation. */
const PRESETS = [512, 1024, 2048, 4096, 8192, 16384, 32768];

/** Where the slider starts, unless the VM holds less than that. */
const FIRST = PRESETS[0] ?? MEMORY_MIN;

/** Top of the slider for a host that reports no memory. */
const LAST = PRESETS.at(-1) ?? FIRST;

/** How close to a usual size the handle snaps onto it, as a share of the slider. */
const SNAP = 0.03;

export interface MemoryScale {
  /** Ends of the slider, in MiB. */
  min: number;
  max: number;
  /** The sizes the handle snaps to and the arrow keys step through, ends included. */
  stops: number[];
}

/**
 * The memory of the host as people know it. A 16 GiB machine reports a little
 * less than 16 GiB, because the firmware keeps some for itself, and nobody
 * thinks of it as a 15.6 GiB machine.
 */
export function nominalHost(hostMib: number): number {
  return Math.max(1, Math.ceil(hostMib / 1024)) * 1024;
}

/**
 * The slider of a VM: from 512 MiB to the memory of the host, and further when
 * the VM already holds more, which is what a VM moved to a smaller machine
 * looks like. A host larger than the usual sizes gets the next powers of two.
 */
export function memoryScale(value: number, hostMib?: number): MemoryScale {
  const top = hostMib && hostMib > 0 ? nominalHost(hostMib) : LAST;
  const min = value > 0 && value < FIRST ? MEMORY_MIN : FIRST;
  const max = Math.max(top, value, min * 2);
  const usual = [...PRESETS];
  for (let next = LAST * 2; next <= top; next *= 2) usual.push(next);
  const stops = [min, ...usual.filter((mib) => mib > min && mib < top), top, max];
  return { min, max, stops: [...new Set(stops)].sort((a, b) => a - b) };
}

/**
 * Place of a size on the slider, from 0 to 1. The scale is logarithmic: going
 * from 1 to 2 GiB is as much of a change for a VM as going from 8 to 16, and
 * the usual sizes, each twice the one before, end up evenly spaced.
 */
export function placeOf(scale: MemoryScale, mib: number): number {
  const low = Math.log2(scale.min);
  const span = Math.log2(scale.max) - low;
  if (span <= 0) return 0;
  return Math.min(1, Math.max(0, (Math.log2(Math.max(mib, 1)) - low) / span));
}

/**
 * Size at a place on the slider: a usual size when the handle is close to one,
 * otherwise a free size, rounded so it stays readable (64 MiB under 2 GiB,
 * 256 MiB above).
 */
export function sizeAt(scale: MemoryScale, place: number): number {
  const near = scale.stops.find((mib) => Math.abs(placeOf(scale, mib) - place) <= SNAP);
  if (near !== undefined) return near;
  const low = Math.log2(scale.min);
  const raw = 2 ** (low + place * (Math.log2(scale.max) - low));
  const grain = raw < 2048 ? 64 : 256;
  return Math.min(scale.max, Math.max(scale.min, Math.round(raw / grain) * grain));
}

/** The next stop up or down from a size, for the arrow keys. */
export function stepFrom(scale: MemoryScale, value: number, direction: 1 | -1): number {
  if (direction > 0) return scale.stops.find((mib) => mib > value) ?? scale.max;
  return [...scale.stops].reverse().find((mib) => mib < value) ?? scale.min;
}

/**
 * The stops whose size is written under the slider. A name is centred on its
 * stop and only kept when it clears the names already kept, the two ends
 * first, so they can never run into each other whatever the width.
 */
export function namedStops(
  scale: MemoryScale,
  trackPx: number,
  widthOf: (mib: number) => number,
  spacing = 8,
): number[] {
  const order = [
    scale.min,
    scale.max,
    ...scale.stops.filter((m) => m !== scale.min && m !== scale.max),
  ];
  const kept: { mib: number; from: number; to: number }[] = [];
  for (const mib of order) {
    const centre = placeOf(scale, mib) * trackPx;
    const half = widthOf(mib) / 2;
    const from = centre - half;
    const to = centre + half;
    if (kept.every((k) => to + spacing <= k.from || from >= k.to + spacing)) {
      kept.push({ mib, from, to });
    }
  }
  return kept.map((k) => k.mib).sort((a, b) => a - b);
}
