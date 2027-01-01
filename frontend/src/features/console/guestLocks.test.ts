import RFB from "@novnc/novnc";
import { expect, it, vi } from "vitest";

import { followLocks, VMWARE_LEDS } from "./guestLocks";

const send = vi.hoisted(() => vi.fn());
vi.mock("@novnc/novnc", () => ({ default: { messages: { clientEncodings: send } } }));

const fake = (waiting: number[]) => {
  const rfb = {
    _sock: {
      rQwait: (_what: string, count: number) => count === 4 && waiting.length === 0,
      rQshift32: () => waiting.shift(),
    },
    _FBU: { encoding: VMWARE_LEDS },
    _remoteCapsLock: null as boolean | null,
    _remoteNumLock: null as boolean | null,
    _handleRect: vi.fn(() => true),
    _handleLedEvent() {
      this._remoteCapsLock = true;
      this._remoteNumLock = false;
      return true;
    },
    _sendEncodings: () =>
      (RFB as unknown as { messages: { clientEncodings: typeof send } }).messages.clientEncodings(
        "sock",
        [1],
      ),
  };
  return rfb;
};

it("hears the lock keys of QEMU and of ESXi, and nothing before they are told", () => {
  const rfb = fake([2]);
  const plain = rfb._handleRect;
  const changed = vi.fn();
  followLocks(rfb as unknown as RFB, changed);
  expect(changed).not.toHaveBeenCalled();
  rfb._sendEncodings();
  expect(send).toHaveBeenCalledWith("sock", [1, VMWARE_LEDS]);

  expect(rfb._handleRect()).toBe(true);
  expect(changed).toHaveBeenLastCalledWith({ caps: false, num: true });
  expect([rfb._remoteCapsLock, rfb._remoteNumLock]).toEqual([false, true]);
  // Not all there yet: noVNC calls again.
  expect(rfb._handleRect()).toBe(false);
  expect(changed).toHaveBeenCalledTimes(1);

  rfb._handleLedEvent();
  expect(changed).toHaveBeenLastCalledWith({ caps: true, num: false });
  rfb._FBU.encoding = 7;
  rfb._handleRect();
  expect(plain).toHaveBeenCalledTimes(1);
});
