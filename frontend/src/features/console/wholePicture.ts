import RFB from "@novnc/novnc";

// With several people on a console, QEMU before 11.2 can drop pieces of the
// picture it was about to send: a moving window leaves parts of itself behind.
// Once the movement stops, the whole picture is asked again, once.
const QUIET_MS = 300;
// Fewer updates in a row are a blinking cursor or a clock, not a movement.
const MOVEMENT = 5;

interface Internals {
  _sock: unknown;
  _fbWidth: number;
  _fbHeight: number;
  _display: { flip(fromQueue?: boolean): void };
}
interface Messages {
  fbUpdateRequest(
    sock: unknown,
    incremental: boolean,
    x: number,
    y: number,
    width: number,
    height: number,
  ): void;
}

/** Repairs the picture of rfb after each movement; returns what stops it. */
export function repairAfterMovement(rfb: RFB, shared: () => boolean): () => void {
  const inside = rfb as unknown as Internals;
  const display = inside._display;
  const flip = display.flip.bind(display);
  let updates = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const quiet = () => {
    // Never during the movement: a second request while QEMU is still
    // preparing an answer can leave the console frozen.
    if (updates >= MOVEMENT && shared()) {
      const { messages } = RFB as unknown as { messages: Messages };
      messages.fbUpdateRequest(inside._sock, false, 0, 0, inside._fbWidth, inside._fbHeight);
    }
    updates = 0;
  };
  display.flip = (fromQueue) => {
    // Without it, an update that waited for a picture would wait again, for ever.
    flip(fromQueue);
    updates += 1;
    clearTimeout(timer);
    timer = setTimeout(quiet, QUIET_MS);
  };
  return () => {
    clearTimeout(timer);
    display.flip = flip;
  };
}
