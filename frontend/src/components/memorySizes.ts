/** The memory sizes the picker offers, and how a size maps to a position. */

/** Smallest the field accepts, and the multiple libvirt wants. */
export const MEMORY_MIN = 256;
export const MEMORY_STEP = 4;

/** Common memory sizes in MiB, from a small appliance to a large workstation. */
const COMMON = [
  256, 512, 1024, 1536, 2048, 3072, 4096, 6144, 8192, 12288, 16384, 24576, 32768, 49152, 65536,
  98304, 131072,
];

/** Ceiling for a host that reports no memory. */
const LARGEST = COMMON.at(-1) ?? MEMORY_MIN;

/**
 * The stops of the slider: the common sizes that fit in the host, and the size
 * in use when it is not one of them, so the handle always sits on the value.
 * A VM carrying more memory than this host has keeps its size as the last stop,
 * which is what a VM moved to a smaller machine looks like.
 */
export function memoryStops(value: number, hostMib?: number): number[] {
  const ceiling = hostMib && hostMib > 0 ? hostMib : LARGEST;
  const stops = COMMON.filter((mib) => mib <= ceiling);
  if (stops.length === 0) stops.push(MEMORY_MIN);
  if (value > 0 && !stops.includes(value)) {
    stops.push(value);
    stops.sort((a, b) => a - b);
  }
  return stops;
}

/** Index of the stop closest to a size, for a value typed between two stops. */
export function nearestStop(stops: number[], value: number): number {
  let best = 0;
  let smallest = Number.POSITIVE_INFINITY;
  stops.forEach((mib, index) => {
    const gap = Math.abs(mib - value);
    if (gap < smallest) {
      best = index;
      smallest = gap;
    }
  });
  return best;
}

/**
 * Stops whose size is written under the slider: the round ones, far enough
 * apart that the names never run into each other, and the largest one, so the
 * end of the slider always says where it goes.
 */
export function namedStops(stops: number[]): number[] {
  const end = stops.length - 1;
  const gap = Math.max(2, Math.ceil(stops.length / 5));
  const named: number[] = [];
  stops.forEach((mib, index) => {
    const previous = named.at(-1);
    const round = Number.isInteger(Math.log2(mib));
    if (round && (previous === undefined || index - previous >= gap)) named.push(index);
  });
  while (named.length > 0 && end - (named.at(-1) ?? 0) < gap) named.pop();
  if (named.at(-1) !== end) named.push(end);
  return named;
}
