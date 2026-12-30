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

  it("is resized by its edges and corners, within the main window", () => {
    render(
      <Dialog open onOpenChange={() => undefined} title="Préférences" buttons={null}>
        body
      </Dialog>,
    );
    const dialog = screen.getByRole("dialog");
    const pull = (edge: string, x: number, y: number) => {
      const handle = dialog.querySelector(`.frame-${edge}`) as HTMLElement;
      fireEvent.pointerDown(handle, { button: 0, clientX: 0, clientY: 0, pointerId: 1 });
      fireEvent.pointerMove(handle, { clientX: x, clientY: y, pointerId: 1 });
      fireEvent.pointerUp(handle, { pointerId: 1 });
      const { width, height } = dialog.style;
      return [width, height, dialog.style.getPropertyValue("--grow")];
    };
    expect(pull("se", 50, 20)).toEqual(["min(450px, 100vw)", "min(320px, 100vh)", "20px"]);
    // The box is always the one of beforeAll here.
    expect(pull("n", 0, 40)).toEqual(["min(400px, 100vw)", "min(260px, 100vh)", "-40px"]);
    expect(pull("w", -9999, 0)[0]).toBe("min(700px, 100vw)");
    expect(pull("e", -9999, 0)[0]).toBe("min(300px, 100vw)");
    expect(pull("s", 0, -9999)[1]).toBe("min(150px, 100vh)");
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
