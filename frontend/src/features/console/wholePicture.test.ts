import type RFB from "@novnc/novnc";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { repairAfterMovement } from "./wholePicture";

const { ask } = vi.hoisted(() => ({ ask: vi.fn() }));
vi.mock("@novnc/novnc", () => ({ default: { messages: { fbUpdateRequest: ask } } }));

const drawn = vi.fn();
let shared = true;
let stop: () => void;
let display: { flip: (fromQueue?: boolean) => void };

function move(updates: number, every = 30): void {
  for (let i = 0; i < updates; i += 1) {
    display.flip();
    vi.advanceTimersByTime(every);
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  ask.mockClear();
  drawn.mockClear();
  shared = true;
  display = { flip: drawn };
  const rfb = { _sock: "sock", _fbWidth: 1280, _fbHeight: 768, _display: display };
  stop = repairAfterMovement(rfb as unknown as RFB, () => shared);
});

afterEach(() => {
  stop();
  vi.useRealTimers();
});

it("asks the whole picture once, after the movement", () => {
  move(20);
  expect(ask).not.toHaveBeenCalled();
  expect(drawn).toHaveBeenCalledTimes(20);
  vi.advanceTimersByTime(300);
  expect(ask).toHaveBeenCalledExactlyOnceWith("sock", false, 0, 0, 1280, 768);
  // Its answer is an update too: it must not start another one.
  move(1, 5000);
  expect(ask).toHaveBeenCalledTimes(1);
});

it("leaves a blinking cursor and a console with one person alone", () => {
  move(20, 500);
  expect(ask).not.toHaveBeenCalled();
  shared = false;
  move(20);
  vi.advanceTimersByTime(300);
  expect(ask).not.toHaveBeenCalled();
});

it("asks nothing once the console is closed", () => {
  move(20);
  stop();
  vi.advanceTimersByTime(5000);
  expect(ask).not.toHaveBeenCalled();
});

it("tells an update that waited from a new one", () => {
  // Put back in the queue it comes from, it would hang the window.
  display.flip(true);
  expect(drawn).toHaveBeenCalledExactlyOnceWith(true);
});
