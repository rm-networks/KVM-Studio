/** The free drivers of Windows that some functions need: the person installs them. */
export const DRIVERS = { npcap: "Npcap", usbdk: "UsbDk" } as const;
export type DriverId = keyof typeof DRIVERS;

/** The driver whose absence an error tells. */
export function driverFor(code: string): DriverId | null {
  if (code === "net.needs_npcap") return "npcap";
  return code === "usb.needs_usbdk" ? "usbdk" : null;
}

/** What installs one from a notice; none for a sharing account. */
let installer: ((driver: DriverId) => void) | null = null;

export function setDriverInstaller(install: typeof installer): void {
  installer = install;
}

export function driverInstaller(code: string): { name: string; install: () => void } | null {
  const driver = driverFor(code);
  const install = installer;
  return driver && install ? { name: DRIVERS[driver], install: () => install(driver) } : null;
}
