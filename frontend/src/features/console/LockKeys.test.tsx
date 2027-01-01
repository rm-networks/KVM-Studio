import { render } from "@testing-library/react";
import { expect, it } from "vitest";

import "../../i18n";
import type { ConsoleHandle } from "./consoleRegistry";
import { LockKeys } from "./LockKeys";

const handle = (rest: Partial<ConsoleHandle>): ConsoleHandle => ({
  sendKeys: () => undefined,
  grab: () => undefined,
  grabbed: true,
  ...rest,
});

it("shows the lock keys of the guest while the keyboard goes to it, if they are known", () => {
  const locks = { caps: true, num: false };
  const { container, rerender } = render(<LockKeys vmConsole={handle({ locks })} />);
  const shown = [...container.querySelectorAll("[data-on]")];
  expect(shown.map((e) => [e.textContent, e.getAttribute("data-on")])).toEqual([
    ["Maj", "true"],
    ["Num", "false"],
  ]);
  for (const other of [null, handle({}), handle({ locks, grabbed: false })]) {
    rerender(<LockKeys vmConsole={other} />);
    expect(container.textContent).toBe("");
  }
});
