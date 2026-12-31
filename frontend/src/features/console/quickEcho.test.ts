import RFB from "@novnc/novnc";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { quickEcho } from "./quickEcho";

const send = vi.hoisted(() => vi.fn());
vi.mock("@novnc/novnc", () => ({ default: { messages: { QEMUExtendedKeyEvent: send } } }));

const fake = (values = {}) =>
  ({
    viewOnly: false,
    _sock: "sock",
    _rfbConnectionState: "connected",
    _qemuExtKeyEventSupported: true,
    ...values,
  }) as unknown as RFB;

describe("quickEcho", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    send.mockClear();
  });

  it("asks for the picture for a while after each input, then stops", () => {
    const screen = document.createElement("div");
    const echo = quickEcho(fake(), screen);
    screen.dispatchEvent(new KeyboardEvent("keydown"));
    vi.advanceTimersByTime(100);
    expect(send).toHaveBeenCalledTimes(5);
    // The release of no key at all.
    expect(send).toHaveBeenLastCalledWith("sock", 0, false, 0);
    screen.dispatchEvent(new MouseEvent("mousedown"));
    vi.advanceTimersByTime(2000);
    const told = send.mock.calls.length;
    expect(told).toBeLessThan(22);
    vi.advanceTimersByTime(2000);
    expect(send).toHaveBeenCalledTimes(told);
    echo.input();
    vi.advanceTimersByTime(30);
    expect(send).toHaveBeenCalledTimes(told + 1);
    echo.close();
    vi.advanceTimersByTime(300);
    screen.dispatchEvent(new KeyboardEvent("keydown"));
    vi.advanceTimersByTime(300);
    expect(send).toHaveBeenCalledTimes(told + 1);
  });

  it("says nothing to another server than QEMU, once cut, or when only looking", () => {
    const screen = document.createElement("div");
    for (const values of [
      { viewOnly: true },
      { _qemuExtKeyEventSupported: false },
      { _rfbConnectionState: "disconnected" },
    ]) {
      quickEcho(fake(values), screen);
      screen.dispatchEvent(new KeyboardEvent("keydown"));
      vi.advanceTimersByTime(400);
    }
    expect(send).not.toHaveBeenCalled();
  });
});
