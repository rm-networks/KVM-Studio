import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import "../i18n";
import { MemoryField } from "./MemoryField";
import { memoryStops, namedStops, nearestStop } from "./memorySizes";

describe("memoryStops", () => {
  it("keeps the common sizes that fit in the host", () => {
    const stops = memoryStops(2048, 8192);
    expect(stops).toEqual([256, 512, 1024, 1536, 2048, 3072, 4096, 6144, 8192]);
  });

  it("adds the size in use when it is not a common one", () => {
    expect(memoryStops(3000, 8192)).toContain(3000);
    expect(memoryStops(3000, 8192).indexOf(3000)).toBe(5); // sorted, between 2048 and 3072
  });

  it("offers no common size larger than the host, but keeps the one in use", () => {
    expect(memoryStops(2048, 4096)).toEqual([256, 512, 1024, 1536, 2048, 3072, 4096]);
    expect(memoryStops(65536, 4096)).toEqual([256, 512, 1024, 1536, 2048, 3072, 4096, 65536]);
  });

  it("always offers one stop, even on a tiny host", () => {
    expect(memoryStops(0, 128)).toEqual([256]);
  });
});

describe("namedStops", () => {
  it("spreads the names out and always names the largest size", () => {
    const stops = memoryStops(2048, 16384);
    const named = namedStops(stops).map((i) => stops[i]);
    expect(named[0]).toBe(256);
    expect(named.at(-1)).toBe(16384);
    expect(named.length).toBeLessThanOrEqual(5);
  });
});

describe("nearestStop", () => {
  it("puts the handle on the closest stop of a size typed between two", () => {
    expect(nearestStop([1024, 2048, 4096], 1800)).toBe(1);
    expect(nearestStop([1024, 2048, 4096], 4000)).toBe(2);
  });
});

describe("MemoryField", () => {
  it("picks a common size with the slider and an exact one with the field", () => {
    const onChange = vi.fn();
    render(
      <MemoryField value={2048} onChange={onChange} hostMib={16384} label="Mémoire de la VM" />,
    );

    const slider = screen.getByRole("slider", { name: "Mémoire de la VM" });
    expect(slider.getAttribute("aria-valuetext")).toBe("2 Gio");
    // Stops: 256, 512, 1024, 1536, 2048, 3072, 4096, 6144, 8192, 12288, 16384.
    fireEvent.change(slider, { target: { value: "6" } });
    expect(onChange).toHaveBeenCalledWith(4096);

    fireEvent.change(screen.getByDisplayValue("2048"), { target: { value: "3000" } });
    expect(onChange).toHaveBeenCalledWith(3000);
  });

  it("names a few sizes under the slider, the largest one included", () => {
    render(<MemoryField value={2048} onChange={() => undefined} hostMib={8192} label="Mémoire" />);
    // Stops: 256, 512, 1024, 1536, 2048, 3072, 4096, 6144, 8192.
    expect(screen.getByText("256 Mio")).toBeTruthy();
    expect(screen.getByText("8 Gio")).toBeTruthy();
    // 512 MiB sits right next to 256 MiB: naming both would overlap.
    expect(screen.queryByText("512 Mio")).toBeNull();
  });

  it("keeps the size of a VM that carries more memory than the host", () => {
    render(<MemoryField value={8192} onChange={() => undefined} hostMib={3072} label="Mémoire" />);
    const slider = screen.getByRole("slider", { name: "Mémoire" });
    expect(slider.getAttribute("aria-valuetext")).toBe("8 Gio");
    expect(screen.getByText("8 Gio")).toBeTruthy();
  });
});
