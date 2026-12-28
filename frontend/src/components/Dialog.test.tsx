import { fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { Dialog } from "./Dialog";

describe("Dialog", () => {
  beforeAll(() => {
    // Not in jsdom.
    HTMLElement.prototype.setPointerCapture = () => undefined;
    HTMLElement.prototype.getBoundingClientRect = () =>
      ({ left: 300, right: 700, top: 200, bottom: 500, width: 400, height: 300 }) as DOMRect;
  });

  it("moves by its title bar and opens centred again", () => {
    const view = (open: boolean) => (
      <Dialog open={open} onOpenChange={() => undefined} title="Préférences" buttons={null}>
        body
      </Dialog>
    );
    const { rerender } = render(view(true));
    const bar = screen.getByText("Préférences").parentElement as HTMLElement;
    fireEvent.pointerDown(bar, { button: 0, clientX: 100, clientY: 100, pointerId: 1 });
    fireEvent.pointerMove(bar, { clientX: 140, clientY: 130, pointerId: 1 });
    fireEvent.pointerUp(bar, { pointerId: 1 });
    expect(screen.getByRole("dialog").style.inset).toBe("30px -40px -30px 40px");
    fireEvent.pointerMove(bar, { clientX: 300, clientY: 300, pointerId: 1 });
    expect(screen.getByRole("dialog").style.inset).toBe("30px -40px -30px 40px");
    rerender(view(false));
    rerender(view(true));
    expect(screen.getByRole("dialog").style.inset).toBe("0px 0px 0px 0px");
  });

  it("stays when something beside it is clicked", async () => {
    const onOpenChange = vi.fn();
    render(
      <Dialog open onOpenChange={onOpenChange} title="Préférences" buttons={null}>
        body
      </Dialog>,
    );
    // Radix listens a moment after it opens.
    await new Promise((done) => setTimeout(done, 10));
    fireEvent.pointerDown(document.querySelector(".dialog-overlay") as Element);
    fireEvent.click(document.querySelector(".dialog-overlay") as Element);
    expect(onOpenChange).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
