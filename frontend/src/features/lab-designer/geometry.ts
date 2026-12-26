import type { LabMap } from "../../api/client";

export interface Point {
  x: number;
  y: number;
}
export type Places = Record<string, Point>;

/** The smallest box: one with many cables is taller, a port for each. */
export const BOX = { width: 176, height: 50 };
const PORT_GAP = 11;
const GAP = 34;
const MARGIN = 24;
const COLUMN = { left: MARGIN, middle: 330, right: 640 };

export const networkBox = (name: string) => `n:${name}`;
export const vmBox = (uuid: string) => `v:${uuid}`;

type Heights = Record<string, number>;

/** How tall each box is: enough for all of its ports on the same side. */
export function heights(map: LabMap): Heights {
  const found: Heights = {};
  const known = new Set(map.networks.map((n) => n.name));
  const tall = (ports: number) => Math.max(BOX.height, (ports + 1) * PORT_GAP);
  for (const n of map.networks) {
    const joined = map.vms.flatMap((vm) => vm.nics).filter((nic) => nic.network === n.name);
    found[networkBox(n.name)] = tall(joined.length);
  }
  for (const vm of map.vms) {
    found[vmBox(vm.uuid)] = tall(vm.nics.filter((nic) => known.has(nic.network ?? "")).length);
  }
  return found;
}

/** Networks in the middle; what joins several of them on the left, the rest on the right. */
export function arranged(map: LabMap): Places {
  const next = { left: MARGIN, middle: MARGIN, right: MARGIN };
  const tall = heights(map);
  const places: Places = {};
  const put = (box: string, column: keyof typeof COLUMN) => {
    places[box] = { x: COLUMN[column], y: next[column] };
    next[column] += (tall[box] ?? BOX.height) + GAP;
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

const overlaps = (a: Point, tallA: number, b: Point, tallB: number) =>
  Math.abs(a.x - b.x) < BOX.width && a.y < b.y + tallB && b.y < a.y + tallA;

/** Where each box is: where it was put, or the first free place of its column. */
export function placed(map: LabMap): Places {
  const usual = arranged(map);
  const tall = heights(map);
  const of = (box: string) => tall[box] ?? BOX.height;
  const found: Places = {};
  for (const box of Object.keys(usual)) {
    const kept = map.places[box];
    if (kept) found[box] = kept;
  }
  for (const [box, at] of Object.entries(usual)) {
    if (found[box]) continue;
    const spot = { ...at };
    while (Object.entries(found).some(([b, other]) => overlaps(other, of(b), spot, of(box)))) {
      spot.y += BOX.height + GAP;
    }
    found[box] = spot;
  }
  return found;
}

/** The size of the drawing: every box, and room to put another one. */
export function extent(places: Places, tall: Heights): { width: number; height: number } {
  const all = Object.values(places);
  return {
    width: Math.max(860, ...all.map((p) => p.x + BOX.width + MARGIN)),
    height: Math.max(
      420,
      ...Object.entries(places).map(([box, p]) => p.y + (tall[box] ?? BOX.height) + MARGIN),
    ),
  };
}

/** How much a drawing is reduced to fit; below three quarters its texts are too small to read. */
export const fitting = (width: number, room: number | null): number =>
  room === null ? 1 : Math.min(1, Math.max(0.75, room / width));

/** A cable between a machine and a network, from a port to a port. */
export interface Cable {
  from: Point;
  to: Point;
  path: string;
  middle: Point;
}
type Side = "left" | "right";

/** Which side of each box a cable leaves by: the ones that face each other. */
function sides(vm: Point, network: Point): [Side, Side] {
  if (vm.x + BOX.width <= network.x) return ["right", "left"];
  if (network.x + BOX.width <= vm.x) return ["left", "right"];
  // One above the other: round the same side.
  return ["right", "right"];
}

const other = (end: { at: readonly [Point, Point] }, which: 0 | 1) => end.at[which === 0 ? 1 : 0];

/** Each cable by the address of its card, and each of its ends on a port of its own. */
export function cables(map: LabMap, places: Places): Map<string, Cable> {
  const tall = heights(map);
  const ends = map.vms.flatMap((vm) =>
    vm.nics.flatMap((nic, index) => {
      const boxes = [vmBox(vm.uuid), networkBox(nic.network ?? "")] as const;
      const [a, b] = [places[boxes[0]], places[boxes[1]]];
      if (!a || !b) return [];
      const [out, into] = sides(a, b);
      return [{ key: cableKey(vm.uuid, nic.mac), boxes, at: [a, b] as const, out, into, index }];
    }),
  );
  /** The ports of a side, in the order of what they lead to: cables cross less. */
  const port = (end: (typeof ends)[number], which: 0 | 1): Point => {
    const box = end.boxes[which];
    const side = which === 0 ? end.out : end.into;
    const same = ends
      .filter((e) => e.boxes[which] === box && (which === 0 ? e.out : e.into) === side)
      .sort((a, b) => other(a, which).y - other(b, which).y || a.index - b.index);
    const at = end.at[which];
    const height = tall[box] ?? BOX.height;
    return {
      x: at.x + (side === "right" ? BOX.width : 0),
      y: at.y + height / 2 + (same.indexOf(end) - (same.length - 1) / 2) * PORT_GAP,
    };
  };
  return new Map(
    ends.map((end) => {
      const from = port(end, 0);
      const to = port(end, 1);
      const reach = Math.max(30, Math.abs(to.x - from.x) / 2);
      const a = from.x + (end.out === "right" ? reach : -reach);
      const b = to.x + (end.into === "right" ? reach : -reach);
      return [
        end.key,
        {
          from,
          to,
          path: `M${from.x} ${from.y} C${a} ${from.y} ${b} ${to.y} ${to.x} ${to.y}`,
          middle: { x: (from.x + 3 * a + 3 * b + to.x) / 8, y: (from.y + to.y) / 2 },
        },
      ];
    }),
  );
}
export const cableKey = (uuid: string, mac: string) => `${uuid} ${mac}`;

/** Where a new cable is pulled from: under the box, away from the ports in use. */
export const freePort = (at: Point, tall: number): Point => ({
  x: at.x + BOX.width / 2,
  y: at.y + tall,
});

/** The box under a point, the last drawn first. */
export function boxAt(places: Places, tall: Heights, at: Point): string | null {
  const under = Object.entries(places).filter(
    ([box, p]) =>
      at.x >= p.x &&
      at.x <= p.x + BOX.width &&
      at.y >= p.y &&
      at.y <= p.y + (tall[box] ?? BOX.height),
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
