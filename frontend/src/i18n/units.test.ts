import { afterEach, describe, expect, it } from "vitest";

import i18n from ".";
import { GIB, formatMemory, formatSize, formatUse, nameUnits } from "./units";

const MIB = 1024 ** 2;

describe("units", () => {
  afterEach(async () => {
    nameUnits("gb");
    await i18n.changeLanguage("fr");
  });

  it("writes every size in the units of the language", async () => {
    const sizes = [0, 10, 700 * MIB, 1.5 * GIB, 20 * GIB, 11.3 * 1024 * GIB];
    await i18n.changeLanguage("fr");
    expect(sizes.map(formatSize)).toEqual(["0 Ko", "1 Ko", "700 Mo", "1,5 Go", "20 Go", "11,3 To"]);
    await i18n.changeLanguage("en");
    expect(sizes.map(formatSize)).toEqual(["0 KB", "1 KB", "700 MB", "1.5 GB", "20 GB", "11.3 TB"]);
    expect(formatSize(1024 * MIB - 1)).toBe("1 GB");
  });

  it("changes the names only, never the count", async () => {
    await i18n.changeLanguage("en");
    expect(formatMemory(8192)).toBe("8 GB");
    nameUnits("gib");
    expect(formatMemory(8192)).toBe("8 GiB");
    expect(i18n.t("disk.newSize")).toBe("New size (GiB)");
    await i18n.changeLanguage("fr");
    expect(formatSize(20 * GIB)).toBe("20 Gio");
    nameUnits("gb");
    expect(formatSize(20 * GIB)).toBe("20 Go");
  });

  it("keeps the exact memory of a VM", async () => {
    await i18n.changeLanguage("en");
    expect([512, 1536, 2100].map(formatMemory)).toEqual(["512 MB", "1.5 GB", "2100 MB"]);
  });

  it("names the unit once when both sizes share it", async () => {
    await i18n.changeLanguage("en");
    expect(formatUse(3.2 * GIB, 16 * GIB)).toBe("3.2 of 16 GB");
    expect(formatUse(202.6 * GIB, 11.3 * 1024 * GIB)).toBe("202.6 GB of 11.3 TB");
  });
});
