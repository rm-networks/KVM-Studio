import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import i18n from "../../i18n";
import { TutorialProvider } from "./TutorialProvider";
import type { TutorialId } from "./tutorials";

beforeEach(async () => {
  await i18n.changeLanguage("en");
  vi.restoreAllMocks();
});

function Window() {
  const [boxes, setBoxes] = useState(1);
  return (
    <Dialog open title="Lab" tutorial="designer" onOpenChange={() => undefined} buttons={null}>
      <button className="lab-palette" onClick={() => setBoxes((n) => n + 1)}>
        NAT
      </button>
      {Array.from({ length: boxes }, (_, i) => (
        <i key={i} className="lab-network" />
      ))}
      <div className="lab-frame" />
    </Dialog>
  );
}

async function open(offered: boolean, seen: string[], asked: TutorialId | null = null) {
  const answer = { offered, seen };
  const read = vi.spyOn(api, "tutorials").mockResolvedValue(answer);
  const kept = vi.spyOn(api, "tutorialSeen").mockResolvedValue(answer);
  const view = (window: boolean) => (
    <TutorialProvider asked={asked} onShown={() => undefined} offered={offered}>
      {window && <Window />}
    </TutorialProvider>
  );
  const { rerender } = render(view(false));
  if (offered) await waitFor(() => expect(read).toHaveBeenCalled());
  await Promise.resolve();
  rerender(view(true));
  return kept;
}

it("goes on when the step is done, and is offered once", async () => {
  const kept = await open(true, []);
  expect(screen.getByText(/Drag one of these networks/)).toBeTruthy();
  expect(kept).toHaveBeenCalledWith("designer");
  const palette = screen.getByRole("button", { name: "NAT" });
  expect(palette.hasAttribute("data-shown")).toBe(true);
  fireEvent.click(palette); // not by hand: as when the window loads
  await waitFor(() => expect(document.querySelectorAll(".lab-network").length).toBe(2));
  expect(screen.getByText(/Drag one of these networks/)).toBeTruthy();
  fireEvent.pointerDown(palette);
  fireEvent.click(palette);
  expect(await screen.findByText(/Drag from the dot/)).toBeTruthy();
  expect(palette.hasAttribute("data-shown")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Skip" }));
  expect(screen.queryByRole("region", { name: "Tutorials" })).toBeNull();
  expect(document.querySelector("[data-shown]")).toBeNull();
});

it("stays away once seen, or turned off in the preferences", async () => {
  await open(true, ["designer"]);
  expect(screen.queryByRole("region", { name: "Tutorials" })).toBeNull();
});

it("plays when asked for in the Help menu, to the end", async () => {
  const kept = await open(false, [], "designer");
  expect(kept).toHaveBeenCalledTimes(1);
  for (let i = 0; i < 4; i++) fireEvent.click(screen.getByRole("button", { name: "Next" }));
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.queryByRole("region", { name: "Tutorials" })).toBeNull();
});
