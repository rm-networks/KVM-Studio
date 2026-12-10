import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import "../i18n";
import { MemoryField } from "./MemoryField";
import { memoryScale, namedStops, nominalHost, placeOf, sizeAt, stepFrom } from "./memorySizes";

// What a 16 GiB machine reports once the firmware has kept its share.
const HOST_16 = 15977;

describe("nominalHost", () => {
  it("reads a host the way people know it", () => {
    expect(nominalHost(HOST_16)).toBe(16384);
    expect(nominalHost(16384)).toBe(16384);
    expect(nominalHost(3072)).toBe(3072);
  });
});

describe("memoryScale", () => {
  it("goes from 512 MiB to the memory of the host, through the usual sizes", () => {
    const scale = memoryScale(2048, HOST_16);
    expect(scale.min).toBe(512);
    expect(scale.max).toBe(16384);
    expect(scale.stops).toEqual([512, 1024, 2048, 4096, 8192, 16384]);
  });

  it("ends on the host when it sits between two usual sizes", () => {
    expect(memoryScale(2048, 24 * 1024).stops).toEqual([512, 1024, 2048, 4096, 8192, 16384, 24576]);
  });

  it("carries on in powers of two on a large host", () => {
    expect(memoryScale(2048, 128 * 1024).stops.slice(-3)).toEqual([32768, 65536, 131072]);
  });

  it("keeps the size of a VM that holds more than the host", () => {
    const scale = memoryScale(8192, 3072);
    expect(scale.max).toBe(8192);
    expect(scale.stops).toEqual([512, 1024, 2048, 3072, 8192]);
  });

  it("starts lower for a VM under 512 MiB", () => {
    expect(memoryScale(256, HOST_16).min).toBe(256);
  });
});

describe("placeOf", () => {
  it("spaces the usual sizes evenly", () => {
    const scale = memoryScale(2048, HOST_16);
    const places = scale.stops.map((mib) => placeOf(scale, mib));
    expect(places).toEqual([0, 0.2, 0.4, 0.6, 0.8, 1].map((p) => expect.closeTo(p, 6)));
  });
});

describe("sizeAt", () => {
  const scale = memoryScale(2048, HOST_16);

  it("snaps onto a usual size near the handle", () => {
    expect(sizeAt(scale, 0.6)).toBe(4096);
    expect(sizeAt(scale, 0.62)).toBe(4096);
    expect(sizeAt(scale, 0.58)).toBe(4096);
  });

  it("stops on a free, rounded size between two", () => {
    const free = sizeAt(scale, 0.7); // between 4 and 8 GiB
    expect(free).toBeGreaterThan(4096);
    expect(free).toBeLessThan(8192);
    expect(free % 256).toBe(0);
  });
});

describe("stepFrom", () => {
  const scale = memoryScale(2048, HOST_16);

  it("goes to the next usual size, from a free one too", () => {
    expect(stepFrom(scale, 2048, 1)).toBe(4096);
    expect(stepFrom(scale, 2048, -1)).toBe(1024);
    expect(stepFrom(scale, 5000, 1)).toBe(8192);
    expect(stepFrom(scale, 5000, -1)).toBe(4096);
  });

  it("stays at the ends", () => {
    expect(stepFrom(scale, 16384, 1)).toBe(16384);
    expect(stepFrom(scale, 512, -1)).toBe(512);
  });
});

describe("namedStops", () => {
  const width = () => 44;

  it("names every usual size when there is room", () => {
    const scale = memoryScale(2048, HOST_16);
    expect(namedStops(scale, 320, width)).toEqual(scale.stops);
  });

  it("drops the names that would touch, never the ends", () => {
    const scale = memoryScale(2048, HOST_16);
    const named = namedStops(scale, 150, width);
    expect(named[0]).toBe(512);
    expect(named.at(-1)).toBe(16384);
    expect(named.length).toBeLessThan(scale.stops.length);
    const places = named.map((mib) => placeOf(scale, mib) * 150);
    places
      .slice(1)
      .forEach((at, i) => expect(at - (places[i] ?? 0)).toBeGreaterThanOrEqual(44 + 8));
  });
});

describe("MemoryField", () => {
  it("snaps with the slider and takes any size in the field", () => {
    const onChange = vi.fn();
    render(
      <MemoryField value={2048} onChange={onChange} hostMib={HOST_16} label="Mémoire de la VM" />,
    );

    const slider = screen.getByRole("slider", { name: "Mémoire de la VM" });
    expect(slider.getAttribute("aria-valuetext")).toBe("2 Gio");
    fireEvent.change(slider, { target: { value: "610" } });
    expect(onChange).toHaveBeenLastCalledWith(4096);

    fireEvent.change(screen.getByDisplayValue("2048"), { target: { value: "3000" } });
    expect(onChange).toHaveBeenLastCalledWith(3000);
  });

  it("steps through the usual sizes with the arrow keys", () => {
    const onChange = vi.fn();
    render(<MemoryField value={2048} onChange={onChange} hostMib={HOST_16} label="Mémoire" />);
    const slider = screen.getByRole("slider", { name: "Mémoire" });
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    expect(onChange).toHaveBeenLastCalledWith(4096);
    fireEvent.keyDown(slider, { key: "End" });
    expect(onChange).toHaveBeenLastCalledWith(16384);
  });

  it("names the usual sizes up to the host", () => {
    render(
      <MemoryField value={2048} onChange={() => undefined} hostMib={HOST_16} label="Mémoire" />,
    );
    for (const name of ["512 Mio", "1 Gio", "2 Gio", "4 Gio", "8 Gio", "16 Gio"]) {
      expect(screen.getByText(name)).toBeTruthy();
    }
  });

  it("keeps the size of a VM that carries more memory than the host", () => {
    render(<MemoryField value={8192} onChange={() => undefined} hostMib={3072} label="Mémoire" />);
    const slider = screen.getByRole("slider", { name: "Mémoire" });
    expect(slider.getAttribute("aria-valuetext")).toBe("8 Gio");
    expect(screen.getByText("8 Gio")).toBeTruthy();
  });
});
