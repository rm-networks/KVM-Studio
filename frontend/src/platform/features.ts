import type { AppInfo } from "../api/client";
import { speakOfWindows } from "../i18n";

export type Features = AppInfo["features"];

// What the hypervisor of this computer offers. Known once, before anything is
// shown, and the same until the application restarts.
let known: Features = {
  engine: "libvirt",
  usb: true,
  pci: true,
  shared_folders: true,
  suspend: true,
  snapshots_with_memory: true,
  network_addressing: true,
  dhcp_settings: true,
  bridged_network: true,
  routed_network: true,
  vlans: true,
  easy_install: true,
  dhcp_reservations: true,
  live_backup: true,
  remote_disk_copy: true,
  follow_disks: true,
  ssh_terminal: true,
};

export function setFeatures(features: Features): void {
  known = features;
  if (features.engine === "qemu") speakOfWindows();
}

export function features(): Features {
  return known;
}
