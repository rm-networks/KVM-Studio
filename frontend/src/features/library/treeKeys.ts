import type { KeyboardEvent } from "react";

/** Enter and Space act like a click; the arrows go from row to row. */
export function onRowKey(e: KeyboardEvent<HTMLElement>, act: () => void) {
  if (e.key === "Enter" || e.key === " ") act();
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    const rows = [
      ...(e.currentTarget.closest("ul")?.querySelectorAll<HTMLElement>("[tabindex]") ?? []),
    ];
    rows[rows.indexOf(e.currentTarget) + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
  } else return;
  e.preventDefault();
}
