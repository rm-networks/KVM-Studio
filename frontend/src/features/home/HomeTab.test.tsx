import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import "../../i18n";
import { HomeTab } from "./HomeTab";
import { usageLevel } from "../../components/usageLevel";

afterEach(() => vi.unstubAllGlobals());

describe("host usage", () => {
  it("goes from green to orange at 80 % and to red past 95 %", () => {
    expect([0, 79, 80, 95, 96, 100].map(usageLevel)).toEqual([
      "ok",
      "ok",
      "warn",
      "warn",
      "high",
      "high",
    ]);
  });

  it("shows the three meters, and nothing to who does not manage the host", async () => {
    const gib = 1024 ** 3;
    const fetch = vi.fn(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            cpu_percent: 12.4,
            memory_used: 13 * gib,
            memory_total: 16 * gib,
            disk_used: 97 * gib,
            disk_total: 100 * gib,
          }),
        ),
      ),
    );
    vi.stubGlobal("fetch", fetch);
    const { rerender } = render(<HomeTab onNewVm={() => {}} showUsage={false} />);
    expect(fetch).not.toHaveBeenCalled();
    rerender(<HomeTab onNewVm={() => {}} showUsage />);
    const meters = await screen.findAllByRole("meter");
    expect(meters.map((m) => [m.getAttribute("aria-valuenow"), m.className])).toEqual([
      ["12", "usage-bar usage-ok"],
      ["81", "usage-bar usage-warn"],
      ["97", "usage-bar usage-high"],
    ]);
  });
});
