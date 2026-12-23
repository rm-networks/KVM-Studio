import { describe, expect, it } from "vitest";

import { baseName, folderOf, inFolder, isAbsolutePath } from "./paths";

describe("paths of both systems", () => {
  it.each(["/srv/iso", "D:\\ISO", "d:/iso", "\\\\nas\\iso"])("%s is absolute", (path) => {
    expect(isAbsolutePath(path)).toBe(true);
  });
  it.each(["", "iso", "D:", "D:iso", "./iso"])("%s is not", (path) => {
    expect(isAbsolutePath(path)).toBe(false);
  });
  it.each([
    ["/srv/iso/debian.iso", "debian.iso"],
    ["/srv/odd\\name.iso", "odd\\name.iso"],
    ["D:\\ISO\\debian.iso", "debian.iso"],
    ["D:/ISO/debian.iso", "debian.iso"],
    ["debian.iso", "debian.iso"],
  ])("the name of %s", (path, name) => {
    expect(baseName(path)).toBe(name);
  });
  it.each([
    ["/srv/iso/a.iso", "/srv/iso"],
    ["/a.iso", "/"],
    ["D:\\VMs\\a.qcow2", "D:\\VMs"],
    ["D:\\a.qcow2", "D:\\"],
  ])("the folder of %s", (path, folder) => {
    expect(folderOf(path)).toBe(folder);
  });
  it("joins as the folder is written", () => {
    expect(inFolder("/srv/vm/", "a", "b.ova")).toBe("/srv/vm/a/b.ova");
    expect(inFolder("D:\\VMs\\", "b.ova")).toBe("D:\\VMs\\b.ova");
  });
});
