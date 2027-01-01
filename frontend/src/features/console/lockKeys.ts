import RFB from "@novnc/novnc";

/** Caps Lock and Num Lock, as the guest has them. */
export interface Locks {
  caps: boolean;
  num: boolean;
}

// How an ESXi server tells them; noVNC only knows the way of QEMU.
export const VMWARE_LEDS = 0x574d5668;
const NUM = 2;
const CAPS = 4;

interface Internals {
  _sock: { rQwait(what: string, count: number): boolean; rQshift32(): number };
  _FBU: { encoding: number };
  // null: not told, or a key was pressed since.
  _remoteCapsLock: boolean | null;
  _remoteNumLock: boolean | null;
  _handleRect(): boolean;
  _handleLedEvent(): boolean;
  _sendEncodings(): void;
}
interface Messages {
  clientEncodings(sock: unknown, encodings: number[]): void;
}

/** Hears the lock keys of the guest. A server that does not tell them is never heard. */
export function followLocks(rfb: RFB, changed: (locks: Locks) => void): void {
  const inside = rfb as unknown as Internals;
  const { messages } = RFB as unknown as { messages: Messages };
  const rect = inside._handleRect.bind(rfb);
  const leds = inside._handleLedEvent.bind(rfb);
  const ask = inside._sendEncodings.bind(rfb);
  const tell = () =>
    changed({ caps: inside._remoteCapsLock === true, num: inside._remoteNumLock === true });

  inside._handleLedEvent = () => {
    const read = leds();
    if (read) tell();
    return read;
  };
  inside._handleRect = () => {
    if (inside._FBU.encoding !== VMWARE_LEDS) return rect();
    if (inside._sock.rQwait("LED status", 4)) return false;
    const state = inside._sock.rQshift32();
    // noVNC then sets those of the guest to those of this keyboard, as with QEMU.
    inside._remoteCapsLock = (state & CAPS) !== 0;
    inside._remoteNumLock = (state & NUM) !== 0;
    tell();
    return true;
  };
  inside._sendEncodings = () => {
    const send = messages.clientEncodings;
    messages.clientEncodings = (sock, encodings) => send(sock, [...encodings, VMWARE_LEDS]);
    try {
      ask();
    } finally {
      messages.clientEncodings = send;
    }
  };
}
