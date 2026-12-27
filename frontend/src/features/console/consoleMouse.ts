import type RFB from "@novnc/novnc";

import type { Config } from "../../api/client";
import { isBlank, pointerImage, type PointerImage } from "./pointerShapes";

/** Preferences > Interface: the pointer over the consoles, and whether a click keeps the mouse. */
export type MouseSettings = Pick<Config["ui"], "vm_pointer" | "vm_pointer_always" | "vm_mouse">;

let settings: MouseSettings = { vm_pointer: "dot", vm_pointer_always: false, vm_mouse: "free" };
const listeners = new Set<() => void>();

export function setConsoleMouse(next: MouseSettings): void {
  settings = next;
  for (const listener of listeners) listener();
}

type Change = (rgba: Uint8Array, hotx: number, hoty: number, w: number, h: number) => void;
interface Internals {
  // The target comes with the connection: nothing can be drawn before.
  _cursor: { change: Change; _target: HTMLElement | null };
  _canvas: HTMLCanvasElement;
}

// What noVNC puts over the page while a button is held, to follow the mouse.
const CAPTURE_ID = "noVNC_mouse_capture_elem";
const EVENTS = ["mousedown", "mouseup", "mousemove", "wheel"] as const;

/** The mouse of a console, as asked in the Preferences; close undoes everything. */
export function followMouse(rfb: RFB, screen: HTMLElement): { release(): void; close(): void } {
  const { _cursor: cursor, _canvas: canvas } = rfb as unknown as Internals;
  const change = cursor.change.bind(cursor);
  let guest = pointerImage("none");
  let shown = guest;

  // With the mouse kept, the browser shows no pointer: it is drawn here.
  const drawn = document.createElement("canvas");
  drawn.className = "console-pointer";
  let wanted = false;
  let x = 0;
  let y = 0;
  const kept = () => document.pointerLockElement === canvas;
  const place = () => {
    drawn.style.left = `${Math.round(x) - shown.hotx}px`;
    drawn.style.top = `${Math.round(y) - shown.hoty}px`;
  };
  const draw = () => {
    if (!kept() || shown.w === 0) {
      drawn.remove();
      return;
    }
    drawn.width = shown.w;
    drawn.height = shown.h;
    drawn
      .getContext("2d")
      ?.putImageData(new ImageData(new Uint8ClampedArray(shown.rgba), shown.w, shown.h), 0, 0);
    place();
    if (!drawn.isConnected) screen.append(drawn);
  };

  const show = () => {
    const own = settings.vm_pointer_always || isBlank(guest);
    shown = own ? pointerImage(settings.vm_pointer) : guest;
    if (cursor._target) change(shown.rgba, shown.hotx, shown.hoty, shown.w, shown.h);
    draw();
  };
  cursor.change = (rgba, hotx, hoty, w, h) => {
    guest = { rgba, hotx, hoty, w, h } satisfies PointerImage;
    show();
  };

  const keep = () => {
    // Older engines return nothing; a refusal leaves the mouse free.
    const asked = canvas.requestPointerLock() as Promise<void> | undefined;
    asked?.catch(() => (wanted = false));
  };
  const release = () => {
    wanted = false;
    if (kept()) document.exitPointerLock();
  };
  const onChange = () => {
    // Escape is for the VM too, but the browser takes the mouse back with it.
    if (!kept() && wanted && document.hasFocus()) keep();
    draw();
  };

  // The browser says how far the mouse went, noVNC wants to know where it is.
  const onMouse = (e: MouseEvent) => {
    if (!e.isTrusted) return;
    if (!kept()) {
      x = e.clientX;
      y = e.clientY;
      if (e.type === "mousedown" && settings.vm_mouse === "locked" && !rfb.viewOnly) {
        wanted = true;
        keep();
      }
      return;
    }
    e.preventDefault();
    e.stopImmediatePropagation();
    const box = canvas.getBoundingClientRect();
    x = Math.min(Math.max(x + e.movementX, box.left), box.right - 1);
    y = Math.min(Math.max(y + e.movementY, box.top), box.bottom - 1);
    place();
    const { bubbles, cancelable, button, buttons, ctrlKey, shiftKey, altKey, metaKey } = e;
    const at = { clientX: x, clientY: y };
    const init = {
      bubbles,
      cancelable,
      button,
      buttons,
      ctrlKey,
      shiftKey,
      altKey,
      metaKey,
      ...at,
    };
    const capture = document.getElementById(CAPTURE_ID);
    const held = capture && capture.style.display !== "none";
    (held && e.type !== "wheel" ? capture : canvas).dispatchEvent(
      e instanceof WheelEvent
        ? new WheelEvent(e.type, {
            ...init,
            deltaX: e.deltaX,
            deltaY: e.deltaY,
            deltaMode: e.deltaMode,
          })
        : new MouseEvent(e.type, init),
    );
  };

  const onSettings = () => {
    if (settings.vm_mouse === "free") release();
    show();
  };

  listeners.add(onSettings);
  document.addEventListener("pointerlockchange", onChange);
  window.addEventListener("blur", release);
  for (const kind of EVENTS) screen.addEventListener(kind, onMouse, { capture: true });
  show();

  return {
    release,
    close: () => {
      release();
      listeners.delete(onSettings);
      document.removeEventListener("pointerlockchange", onChange);
      window.removeEventListener("blur", release);
      for (const kind of EVENTS) screen.removeEventListener(kind, onMouse, { capture: true });
      drawn.remove();
      cursor.change = change;
    },
  };
}
