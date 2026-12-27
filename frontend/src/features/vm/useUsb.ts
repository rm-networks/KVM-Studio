import { useCallback, useEffect, useState } from "react";

import { api, ApiError, isPeerId, type UsbDevice, type VmSummary } from "../../api/client";

/**
 * USB devices of the host, refreshed when the VM changes state and
 * when the VM menu opens. A LAN guest gets none: the host is not theirs.
 * needsDriver: Windows lends no device before UsbDk is installed.
 */
export function useUsb(vm: VmSummary | null): {
  devices: UsbDevice[];
  needsDriver: boolean;
  reload: () => void;
} {
  const [devices, setDevices] = useState<UsbDevice[]>([]);
  const [needsDriver, setNeedsDriver] = useState(false);
  const [generation, setGeneration] = useState(0);
  // Nor for a VM of another computer.
  const uuid = vm && !isPeerId(vm.uuid) ? vm.uuid : undefined;
  const state = vm?.state;

  useEffect(() => {
    if (!uuid) return;
    let cancelled = false;
    api
      .usbDevices()
      .then((list) => {
        if (cancelled) return;
        setDevices(list);
        setNeedsDriver(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setDevices([]);
        setNeedsDriver(err instanceof ApiError && err.code === "usb.needs_usbdk");
      });
    return () => {
      cancelled = true;
    };
  }, [uuid, state, generation]);

  const reload = useCallback(() => setGeneration((g) => g + 1), []);
  return { devices: uuid ? devices : [], needsDriver: uuid !== undefined && needsDriver, reload };
}
