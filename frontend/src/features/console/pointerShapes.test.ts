import { describe, expect, it } from "vitest";

import { isBlank, pointerImage, POINTERS } from "./pointerShapes";

describe("pointer shapes", () => {
  it.each(POINTERS)("draws %s with its point inside", (style) => {
    const image = pointerImage(style);
    expect(image.rgba).toHaveLength(image.w * image.h * 4);
    expect(isBlank(image)).toBe(style === "none");
    if (style !== "none") {
      expect(image.hotx).toBeLessThan(image.w);
      expect(image.hoty).toBeLessThan(image.h);
    }
  });

  it("takes a transparent picture for a guest that draws its own pointer", () => {
    expect(isBlank({ rgba: new Uint8Array(16), hotx: 0, hoty: 0, w: 2, h: 2 })).toBe(true);
  });
});
