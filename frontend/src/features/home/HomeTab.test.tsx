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

  it("shows cores, threads, model and network, and nothing it does not know", async () => {
    const usage = {
      cpu_percent: 1,
      memory_used: 1,
      memory_total: 2,
      disk_used: 1,
      disk_total: 2,
      processor: { model: "Some CPU", cores: 8, threads: 16 },
      network: [3 * 1024 ** 2, 200],
    };
    const show = (body: object) => {
      vi.stubGlobal(
        "fetch",
        vi.fn(() => Promise.resolve(new Response(JSON.stringify(body)))),
      );
      return render(<HomeTab onNewVm={() => {}} showUsage />);
    };
    const { unmount } = show(usage);
    expect((await screen.findByText("8C/16T")).title).toBe("8 cœurs, 16 threads");
    expect(screen.getByText("Some CPU")).toBeTruthy();
    expect(screen.getByTitle("Réception").textContent).toBe("3 Mo/s");
    expect(screen.getByTitle("Émission").textContent).toBe("0 Ko/s");
    unmount();
    show({ ...usage, processor: { model: "", cores: null, threads: 4 }, network: null });
    expect(await screen.findByText("4 threads")).toBeTruthy();
    expect(screen.queryByTitle("Réception")).toBeNull();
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
            processor: { model: "", cores: null, threads: null },
            network: null,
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
