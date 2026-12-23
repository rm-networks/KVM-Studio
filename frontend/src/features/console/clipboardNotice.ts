import { createContext, useContext, useState } from "react";

/** Preferences > Interface: false never shows the bar. */
export const ClipboardNoticeContext = createContext(true);

// VMs whose bar was closed, until KVM Studio is closed.
const hidden = new Set<string>();

/** Whether the "copy and paste is off" bar of a VM shows, and what closes it. */
export function useClipboardNotice(vm: string): [boolean, () => void] {
  const wanted = useContext(ClipboardNoticeContext);
  const [, redraw] = useState(0);
  const hide = () => {
    hidden.add(vm);
    redraw((n) => n + 1);
  };
  return [wanted && !hidden.has(vm), hide];
}
