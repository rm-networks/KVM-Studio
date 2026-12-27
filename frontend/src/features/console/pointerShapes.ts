import type { Config } from "../../api/client";

export type PointerStyle = Config["ui"]["vm_pointer"];

/** A pointer as noVNC draws it: RGBA pixels, and the pixel that points. */
export interface PointerImage {
  rgba: Uint8Array;
  hotx: number;
  hoty: number;
  w: number;
  h: number;
}

// "X" is black, "o" is white: the two together show on any background.
const DRAWINGS: Record<PointerStyle, { hotx: number; hoty: number; rows: string[] }> = {
  none: { hotx: 0, hoty: 0, rows: [] },
  dot: { hotx: 1, hoty: 1, rows: ["oXo", "X X", "oXo"] },
  disc: {
    hotx: 4,
    hoty: 4,
    rows: [
      "  ooooo  ",
      " oXXXXXo ",
      "oXXXXXXXo",
      "oXXXXXXXo",
      "oXXXXXXXo",
      "oXXXXXXXo",
      "oXXXXXXXo",
      " oXXXXXo ",
      "  ooooo  ",
    ],
  },
  arrow: {
    hotx: 0,
    hoty: 0,
    rows: [
      "X          ",
      "XX         ",
      "XoX        ",
      "XooX       ",
      "XoooX      ",
      "XooooX     ",
      "XoooooX    ",
      "XooooooX   ",
      "XoooooooX  ",
      "XooooooooX ",
      "XoooooXXXXX",
      "XooXooX    ",
      "XoX XooX   ",
      "XX  XooX   ",
      "X    XooX  ",
      "     XooX  ",
      "      XX   ",
    ],
  },
  cross: {
    hotx: 8,
    hoty: 8,
    rows: [
      "       ooo       ",
      "       oXo       ",
      "       oXo       ",
      "       oXo       ",
      "       oXo       ",
      "       oXo       ",
      "       ooo       ",
      "ooooooo   ooooooo",
      "oXXXXXo   oXXXXXo",
      "ooooooo   ooooooo",
      "       ooo       ",
      "       oXo       ",
      "       oXo       ",
      "       oXo       ",
      "       oXo       ",
      "       oXo       ",
      "       ooo       ",
    ],
  },
  circle: {
    hotx: 7,
    hoty: 7,
    rows: [
      "     ooooo     ",
      "   ooXXXXXoo   ",
      "  oXXoooooXXo  ",
      " oXoo     ooXo ",
      " oXo       oXo ",
      "oXo         oXo",
      "oXo         oXo",
      "oXo         oXo",
      "oXo         oXo",
      "oXo         oXo",
      " oXo       oXo ",
      " oXoo     ooXo ",
      "  oXXoooooXXo  ",
      "   ooXXXXXoo   ",
      "     ooooo     ",
    ],
  },
};

export const POINTERS = ["dot", "disc", "arrow", "cross", "circle", "none"] as const;

export function pointerImage(style: PointerStyle): PointerImage {
  const { hotx, hoty, rows } = DRAWINGS[style];
  const w = rows[0]?.length ?? 0;
  const rgba = new Uint8Array(w * rows.length * 4);
  rows.forEach((row, y) => {
    for (let x = 0; x < w; x += 1) {
      if (row[x] === " ") continue;
      rgba.set(row[x] === "o" ? [255, 255, 255, 255] : [0, 0, 0, 255], (y * w + x) * 4);
    }
  });
  return { rgba, hotx, hoty, w, h: rows.length };
}

/** Whether nothing of a pointer shows: the guest draws its own. */
export function isBlank(image: PointerImage): boolean {
  for (let i = 3; i < image.rgba.length; i += 4) if (image.rgba[i]) return false;
  return true;
}
