import RFB from "@novnc/novnc";

// QEMU looks at the screen of the guest the moment a key arrives, before the
// guest could draw anything, then only 80 ms later. Any other input brings that
// back to 30 ms, so the console sends some that means nothing for a while after
// each key, click or move: the release of a key that is not held, which QEMU
// drops. Measured: 81 ms from the key to the picture without it, 31 ms with it.
const EVERY_MS = 20;
const LASTS_MS = 300;
const INPUT = ["keydown", "keyup", "mousedown", "mouseup", "mousemove", "wheel"] as const;

interface Internals {
  _sock: unknown;
  _rfbConnectionState: string;
  // Only QEMU announces it.
  _qemuExtKeyEventSupported: boolean;
}
interface Messages {
  QEMUExtendedKeyEvent(sock: unknown, keysym: number, down: boolean, keycode: number): void;
}

/** Shows what input does to the guest sooner. */
export function quickEcho(rfb: RFB, screen: HTMLElement): { input(): void; close(): void } {
  const inside = rfb as unknown as Internals;
  const { messages } = RFB as unknown as { messages: Messages };
  let until = 0;
  let timer: ReturnType<typeof setInterval> | undefined;
  const stop = () => {
    clearInterval(timer);
    timer = undefined;
  };
  const ask = () => {
    if (performance.now() > until || inside._rfbConnectionState !== "connected") stop();
    else messages.QEMUExtendedKeyEvent(inside._sock, 0, false, 0);
  };
  const input = () => {
    if (rfb.viewOnly || !inside._qemuExtKeyEventSupported) return;
    until = performance.now() + LASTS_MS;
    timer ??= setInterval(ask, EVERY_MS);
  };
  for (const kind of INPUT) screen.addEventListener(kind, input, { capture: true, passive: true });
  return {
    input,
    close: () => {
      stop();
      for (const kind of INPUT) screen.removeEventListener(kind, input, { capture: true });
    },
  };
}
