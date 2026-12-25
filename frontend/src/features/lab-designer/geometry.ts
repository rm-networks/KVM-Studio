import type { LabMap } from "../../api/client";

export interface Point {
  x: number;
  y: number;
}
export type Places = Record<string, Point>;

export const BOX = { width: 176, height: 50 };
const GAP = 34;
const MARGIN = 24;
const COLUMN = { left: MARGIN, middle: 330, right: 640 };

export const networkBox = (name: string) => `n:${name}`;
export const vmBox = (uuid: string) => `v:${uuid}`;

/** Networks in the middle; what joins several of them on the left, the rest on the right. */
export function arranged(map: LabMap): Places {
  const rows = { left: 0, middle: 0, right: 0 };
  const places: Places = {};
  const put = (box: string, column: keyof typeof COLUMN) => {
    places[box] = { x: COLUMN[column], y: MARGIN + rows[column]++ * (BOX.height + GAP) };
  };
  const order = new Map(map.networks.map((n, i) => [n.name, i]));
  const first = (nics: LabMap["vms"][number]["nics"]) =>
    Math.min(...nics.map((nic) => order.get(nic.network ?? "") ?? Infinity), Infinity);
  map.networks.forEach((n) => put(networkBox(n.name), "middle"));
  [...map.vms]
    .sort((a, b) => first(a.nics) - first(b.nics) || a.name.localeCompare(b.name))
    .forEach((vm) => {
      const joined = new Set(vm.nics.map((nic) => nic.network).filter(Boolean));
      put(vmBox(vm.uuid), joined.size > 1 ? "left" : "right");
    });
  return places;
}

const overlaps = (a: Point, b: Point) =>
  Math.abs(a.x - b.x) < BOX.width && Math.abs(a.y - b.y) < BOX.height;

/** Where each box is: where it was put, or the first free place of its column. */
export function placed(map: LabMap): Places {
  const usual = arranged(map);
  const found: Places = {};
  for (const box of Object.keys(usual)) {
    const kept = map.places[box];
    if (kept) found[box] = kept;
  }
  for (const [box, at] of Object.entries(usual)) {
    if (found[box]) continue;
    const spot = { ...at };
    while (Object.values(found).some((other) => overlaps(other, spot))) {
      spot.y += BOX.height + GAP;
    }
    found[box] = spot;
  }
  return found;
}

/** The size of the drawing: every box, and room to put another one. */
export function extent(places: Places): { width: number; height: number } {
  const all = Object.values(places);
  return {
    width: Math.max(860, ...all.map((p) => p.x + BOX.width + MARGIN)),
    height: Math.max(420, ...all.map((p) => p.y + BOX.height + MARGIN)),
  };
}

/** How much a drawing is reduced to fit; below three quarters its texts are too small to read. */
export const fitting = (width: number, room: number | null): number =>
  room === null ? 1 : Math.min(1, Math.max(0.75, room / width));

export const middle = (at: Point): Point => ({
  x: at.x + BOX.width / 2,
  y: at.y + BOX.height / 2,
});

/** The box under a point, the last drawn first. */
export function boxAt(places: Places, at: Point): string | null {
  const under = Object.entries(places).filter(
    ([, p]) => at.x >= p.x && at.x <= p.x + BOX.width && at.y >= p.y && at.y <= p.y + BOX.height,
  );
  return under.at(-1)?.[0] ?? null;
}

/** "10, 20" as numbers; null when it is not a list of VLANs. */
export function parseVlans(text: string): number[] | null {
  const parts = text.split(/[\s,;]+/).filter(Boolean);
  const vlans = parts.map(Number);
  if (vlans.some((v) => !Number.isInteger(v) || v < 1 || v > 4094)) return null;
  return [...new Set(vlans)].sort((a, b) => a - b);
}
