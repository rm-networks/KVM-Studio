import type RFB from "@novnc/novnc";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { followMouse, setConsoleMouse } from "./consoleMouse";
import { pointerImage } from "./pointerShapes";

const FREE = { vm_pointer: "dot", vm_pointer_always: false, vm_mouse: "free" } as const;

let screen: HTMLDivElement;
let canvas: HTMLCanvasElement;
let locked: Element | null;
const change = vi.fn();
let mouse: ReturnType<typeof followMouse>;
let cursor: { change: typeof change; _target: HTMLElement | null };

function lock(on: Element | null) {
  locked = on;
  document.dispatchEvent(new Event("pointerlockchange"));
}

/** What a browser sends: jsdom marks no event of a test as trusted. */
function send(type: string, init: MouseEventInit & { movementX?: number; movementY?: number }) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, ...init });
  const { movementX = 0, movementY = 0 } = init;
  const real = { isTrusted: true, movementX, movementY };
  const seen = new Proxy(event, {
    get: (target, key) => {
      if (key in real) return real[key as keyof typeof real];
      const value = Reflect.get(target, key, target) as unknown;
      return typeof value === "function" ? (value as () => void).bind(target) : value;
    },
  });
  for (const listener of listening[type] ?? []) listener(seen);
}
let listening: Record<string, ((e: MouseEvent) => void)[]>;

beforeEach(() => {
  setConsoleMouse(FREE);
  change.mockClear();
  locked = null;
  screen = document.createElement("div");
  canvas = document.createElement("canvas");
  screen.append(canvas);
  document.body.append(screen);
  canvas.getBoundingClientRect = () => new DOMRect(10, 10, 100, 50);
  canvas.requestPointerLock = vi.fn(() => {
    lock(canvas);
    return Promise.resolve();
  });
  document.exitPointerLock = vi.fn(() => lock(null));
  Object.defineProperty(document, "pointerLockElement", { configurable: true, get: () => locked });
  vi.spyOn(document, "hasFocus").mockReturnValue(true);
  listening = {};
  vi.spyOn(screen, "addEventListener").mockImplementation((type: string, listener: unknown) => {
    (listening[type] ??= []).push(listener as (e: MouseEvent) => void);
  });
  cursor = { change, _target: canvas };
  mouse = followMouse({ _cursor: cursor, _canvas: canvas } as unknown as RFB, screen);
});

afterEach(() => {
  mouse.close();
  screen.remove();
  vi.restoreAllMocks();
});

const drawnWidth = () => (change.mock.lastCall as number[])[3];

describe("pointer of the console", () => {
  it("shows the chosen pointer only when the guest hands none over", () => {
    expect(drawnWidth()).toBe(3);
    setConsoleMouse({ ...FREE, vm_pointer: "arrow" });
    expect(drawnWidth()).toBe(pointerImage("arrow").w);
    cursor.change(new Uint8Array(24 * 24 * 4).fill(255), 0, 0, 24, 24);
    expect(drawnWidth()).toBe(24);
    setConsoleMouse({ ...FREE, vm_pointer: "arrow", vm_pointer_always: true });
    expect(drawnWidth()).toBe(pointerImage("arrow").w);
  });
});

describe("mouse kept in the console", () => {
  it("stays free unless asked", () => {
    send("mousedown", { clientX: 20, clientY: 20 });
    expect(canvas.requestPointerLock).not.toHaveBeenCalled();
  });

  it("adds the movements up, inside the screen of the guest", () => {
    setConsoleMouse({ ...FREE, vm_mouse: "locked" });
    const seen: [number, number][] = [];
    canvas.addEventListener("mousemove", (e) => seen.push([e.clientX, e.clientY]));
    send("mousedown", { clientX: 20, clientY: 20 });
    expect(locked).toBe(canvas);
    send("mousemove", { clientX: 20, clientY: 20, movementX: 30, movementY: -5 });
    send("mousemove", { clientX: 20, clientY: 20, movementX: 500, movementY: 500 });
    expect(seen).toEqual([
      [50, 15],
      [109, 59],
    ]);
  });

  it("takes the mouse again after Escape, not after a release", () => {
    setConsoleMouse({ ...FREE, vm_mouse: "locked" });
    send("mousedown", { clientX: 20, clientY: 20 });
    lock(null);
    expect(locked).toBe(canvas);
    mouse.release();
    expect(locked).toBeNull();
  });

  it("lets go when the window loses the focus or the setting changes", () => {
    setConsoleMouse({ ...FREE, vm_mouse: "locked" });
    send("mousedown", { clientX: 20, clientY: 20 });
    window.dispatchEvent(new Event("blur"));
    expect(locked).toBeNull();
    send("mousedown", { clientX: 20, clientY: 20 });
    expect(locked).toBe(canvas);
    setConsoleMouse(FREE);
    expect(locked).toBeNull();
  });
});
