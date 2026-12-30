import { type CSSProperties, type PointerEvent, type ReactNode, useState } from "react";

import "./WindowFrame.css";

// How much of a moved window stays on screen, so it can always be brought back.
const KEEP_VISIBLE = 80;
const TITLE_HEIGHT = 34;
// How small it gets, of the size it opened with: less would cut its fields and its buttons.
const LEAST = { width: 0.75, height: 0.5 };
const EDGES = ["n", "s", "e", "w", "ne", "nw", "se", "sw"] as const;

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

/** Calls move at each step of a drag, wherever the pointer goes. */
function follow(e: PointerEvent<HTMLElement>, move: (dx: number, dy: number) => void) {
  e.preventDefault();
  const from = e.currentTarget;
  const start = { x: e.clientX, y: e.clientY };
  from.setPointerCapture(e.pointerId);
  const step = (ev: globalThis.PointerEvent) => move(ev.clientX - start.x, ev.clientY - start.y);
  const end = () => {
    from.removeEventListener("pointermove", step);
    from.removeEventListener("pointerup", end);
    from.removeEventListener("pointercancel", end);
  };
  from.addEventListener("pointermove", step);
  from.addEventListener("pointerup", end);
  from.addEventListener("pointercancel", end);
}

interface Frame {
  /** From the centre of the main window. */
  x: number;
  y: number;
  /** null: as wide and as high as it opened. */
  size: { width: number; height: number } | null;
  /** The size it opened with, once it has another. */
  opened: { width: number; height: number } | null;
}

const OPENED: Frame = { x: 0, y: 0, size: null, opened: null };

/**
 * A window over the main one, moved by its title bar and resized by its edges and
 * corners like a desktop window. It opens centred, with its own size: both are
 * dropped while it is closed.
 */
export function useWindowFrame(
  width: number,
  { open = true, height }: { open?: boolean; height?: number } = {},
): {
  style: CSSProperties;
  onPointerDown: (e: PointerEvent<HTMLElement>) => void;
  /** The edges and corners, to put in the frame. */
  handles: ReactNode;
} {
  const [frame, setFrame] = useState(OPENED);
  if (!open && frame !== OPENED) setFrame(OPENED);

  const onPointerDown = (e: PointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    if ((e.target as HTMLElement).closest("button, input, select, textarea, a")) return;
    const box = e.currentTarget.closest("[role='dialog']")?.getBoundingClientRect();
    if (!box) return;
    follow(e, (dx, dy) => {
      const right = window.innerWidth - KEEP_VISIBLE - box.left;
      const down = window.innerHeight - TITLE_HEIGHT - box.top;
      setFrame({
        ...frame,
        x: frame.x + clamp(dx, KEEP_VISIBLE - box.right, right),
        y: frame.y + clamp(dy, -box.top, down),
      });
    });
  };

  const onResize = (e: PointerEvent<HTMLElement>, edge: string) => {
    const box = e.currentTarget.closest("[role='dialog']")?.getBoundingClientRect();
    if (e.button !== 0 || !box) return;
    const opened = frame.opened ?? { width: box.width, height: box.height };
    const width = opened.width * LEAST.width;
    // Its title and its buttons stay whole, even in a window that opened low.
    const height = Math.max(opened.height * LEAST.height, Math.min(opened.height, 150));
    follow(e, (dx, dy) => {
      let { left, top, right, bottom } = box;
      if (edge.includes("w")) left = clamp(left + dx, 0, right - width);
      if (edge.includes("e")) right = clamp(right + dx, left + width, window.innerWidth);
      if (edge.includes("n")) top = clamp(top + dy, 0, bottom - height);
      if (edge.includes("s")) bottom = clamp(bottom + dy, top + height, window.innerHeight);
      setFrame({
        x: (left + right - window.innerWidth) / 2,
        y: (top + bottom - window.innerHeight) / 2,
        size: { width: right - left, height: bottom - top },
        opened,
      });
    });
  };

  // No transform: the engine of the window opens the drop-down lists of a
  // transformed box where that box would be without it.
  const { x, y, size, opened } = frame;
  const style: CSSProperties = {
    inset: `${y}px ${-x}px ${-y}px ${x}px`,
    width: size ? `min(${size.width}px, 100vw)` : `min(${width}px, calc(100vw - 32px))`,
  };
  if (size && opened) {
    style.height = `min(${size.height}px, 100vh)`;
    style.maxHeight = "none";
    // Read by the lists it holds: they take what it gained, or give what it lost.
    Object.assign(style, { "--grow": `${size.height - opened.height}px` });
  } else if (height) style.height = `min(${height}px, calc(100vh - 32px))`;
  return {
    style,
    onPointerDown,
    handles: EDGES.map((edge) => (
      <div
        key={edge}
        className={`frame-edge frame-${edge}`}
        onPointerDown={(e) => onResize(e, edge)}
        aria-hidden
      />
    )),
  };
}
