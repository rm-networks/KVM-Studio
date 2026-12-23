import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { ClipboardNoticeContext, useClipboardNotice } from "./clipboardNotice";

function Bar({ vm }: { vm: string }) {
  const [shown, hide] = useClipboardNotice(vm);
  return shown ? <button onClick={hide}>{vm}</button> : null;
}

it("stays closed for a VM once closed, and never shows when it is not wanted", () => {
  const { unmount } = render(
    <>
      <Bar vm="a" />
      <Bar vm="b" />
    </>,
  );
  fireEvent.click(screen.getByText("a"));
  expect(screen.queryByText("a")).toBeNull();
  unmount();
  const again = render(<Bar vm="a" />);
  expect(again.container.innerHTML).toBe("");
  render(
    <ClipboardNoticeContext.Provider value={false}>
      <Bar vm="b" />
    </ClipboardNoticeContext.Provider>,
  );
  expect(screen.queryByText("b")).toBeNull();
});
