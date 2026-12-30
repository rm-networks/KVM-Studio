import { createContext, useContext } from "react";
import { useTranslation } from "react-i18next";

import { isPeerId, type CdromDevice, type UsbDevice, type VmSummary } from "../../api/client";
import { type MenuEntry, item, sep, sub } from "../../components/menuModel";
import { features } from "../../platform/features";
import { useDriver } from "../../components/useDriver";
import { baseName } from "../../platform/paths";
import { onlyLooks, onlySomeVms } from "../../platform/viewer";
import { useConsole } from "../console/consoleRegistry";
import { hotkeyKeys, hotkeyLabel, useHotkeys } from "../console/hotkeys";
import { formatSize } from "../../i18n/units";
import { useLibraryActions } from "../library/libraryActionsContext";
import { openPluginWindow, usePlugins, vmWindows } from "../plugins/pluginStore";
import { powerActions, vmAllows } from "./power";
import { useVmActions } from "./vmActionsContext";

/** What the VM menu does that lives in the main window (dialogs, tabs). */
export interface VmCommands {
  openTab: (vm: VmSummary) => void;
  settings: (vm: VmSummary) => void;
  snapshots: (vm: VmSummary) => void;
  guestTools: (vm: VmSummary) => void;
  changeMedia: (vm: VmSummary, target: string) => void;
  eject: (vm: VmSummary, target: string) => void;
  usb: (vm: VmSummary, device: UsbDevice, connect: boolean) => void;
  /** Writes on the host: absent for a guest of LAN sharing. */
  exportVm?: (vm: VmSummary) => void;
  backups?: (vm: VmSummary) => void;
  /** Files of the host: absent for a guest of LAN sharing. */
  files?: (vm: VmSummary, paths?: string[] | null) => void;
  /** Copies to a Proxmox VE server: only while connected to one. */
  toServer?: (vm: VmSummary) => void;
  /** Copies between this computer and another KVM Studio. */
  toPeer?: (vm: VmSummary) => void;
  fromPeer?: (vm: VmSummary) => void;
  /** What the plugins add: the owner's. */
  pluginAction?: (vm: VmSummary, plugin: string, action: number, name: string) => void;
}

export const VmCommandsContext = createContext<VmCommands | null>(null);

/**
 * The VM menu: the same entries, in the same order and the same state, in
 * the menu bar (VM menu) and when a VM of the library is right-clicked.
 * Without a VM every entry is greyed out.
 */
export function useVmMenu(
  vm: VmSummary | null,
  drives: CdromDevice[],
  usb: UsbDevice[],
  needsUsbDriver = false,
): MenuEntry[] {
  const { t } = useTranslation();
  const actions = useVmActions();
  const library = useLibraryActions();
  const commands = useContext(VmCommandsContext);
  const vmConsole = useConsole(vm?.uuid);
  const hotkeys = useHotkeys();
  const plugins = usePlugins();
  const installDriver = useDriver();
  // A VM of another KVM Studio: nothing that involves the files of this computer.
  const here = vm === null || !isPeerId(vm.uuid);
  const m = (key: string) => t(`menu.${key}`);
  const on = (run: (vm: VmSummary) => void) => (vm && !onlyLooks() ? () => run(vm) : undefined);
  // What makes, renames, moves or deletes a VM is not for an account kept to some of them.
  const whole = (run: (vm: VmSummary) => void) => (onlySomeVms() ? undefined : on(run));

  const power = powerActions((a) => vm !== null && vmAllows(vm, a)).map((action) =>
    item(
      t(`power.${action}`),
      undefined,
      vm && vmAllows(vm, action) ? () => actions.power(vm, action) : undefined,
    ),
  );

  const removable: MenuEntry[] = drives.map((drive) =>
    sub(
      t("menu.cdrom", {
        target: drive.target,
        media: drive.path ? baseName(drive.path) : t("menu.noMedia"),
      }),
      [
        item(
          m("changeIso"),
          undefined,
          on((v) => commands?.changeMedia(v, drive.target)),
        ),
        item(
          m("eject"),
          undefined,
          drive.path ? on((v) => commands?.eject(v, drive.target)) : undefined,
        ),
      ],
    ),
  );
  const usbEntries: MenuEntry[] = usb.map((device) => {
    const inThis = vm !== null && device.vm === vm.uuid;
    const elsewhere = device.vm !== null && !inThis;
    const details = [
      device.size > 0 ? formatSize(device.size) : null,
      elsewhere ? t("menu.usbInVm", { name: device.vm_name }) : null,
      device.mountpoints.length ? t("menu.usbMounted", { path: device.mountpoints[0] }) : null,
    ].filter(Boolean);
    return {
      kind: "check",
      label: details.length ? `${device.name} (${details.join(", ")})` : device.name,
      checked: inThis,
      disabled: elsewhere || vm?.state !== "running" || onlyLooks(),
      onChange: () => vm && commands?.usb(vm, device, !inThis),
    };
  });
  if (removable.length && usbEntries.length) removable.push(sep);
  removable.push(...usbEntries);
  if (needsUsbDriver) {
    if (removable.length) removable.push(sep);
    removable.push(item(m("usbDriver"), undefined, () => installDriver("usbdk")));
  }

  const offered: MenuEntry[] = plugins.flatMap((plugin) =>
    plugin.vm_actions.map((name, number) =>
      item(
        name,
        undefined,
        on((v) => commands?.pluginAction?.(v, plugin.id, number, name)),
      ),
    ),
  );

  // A plugin runs on this computer: it knows nothing of the VMs of another KVM Studio.
  if (vm && here)
    offered.push(
      ...vmWindows(vm.state).map((offer) =>
        item(
          offer.name,
          undefined,
          on((v) =>
            openPluginWindow({
              ...offer,
              place: { uuid: v.uuid },
              vm: { name: v.name, state: v.state },
            }),
          ),
        ),
      ),
    );

  const manage: MenuEntry[] = [
    item(m("clone"), undefined, whole(actions.clone)),
    item(
      m(vm?.template ? "toVm" : "toTemplate"),
      undefined,
      vm?.state === "shutoff" ? whole(actions.convert) : undefined,
    ),
    ...(commands?.exportVm && here
      ? [item(m("export"), undefined, vm?.state === "shutoff" ? on(commands.exportVm) : undefined)]
      : []),
    ...(commands?.toServer && here
      ? [
          item(
            m("toServer"),
            undefined,
            vm?.state === "shutoff" || (vm?.state === "running" && features().follow_disks)
              ? on(commands.toServer)
              : undefined,
          ),
        ]
      : []),
    ...(commands?.toPeer && here
      ? [item(m("toPeer"), undefined, vm?.state === "shutoff" ? on(commands.toPeer) : undefined)]
      : []),
    ...(commands?.fromPeer && !here
      ? [
          item(
            t("pve.download"),
            undefined,
            vm?.state === "shutoff" ? on(commands.fromPeer) : undefined,
          ),
        ]
      : []),
    item(m("rename"), undefined, whole(actions.rename)),
    ...(here
      ? [
          item(
            t("library.moveTo"),
            undefined,
            whole((v) => library.moveVm(v)),
          ),
        ]
      : []),
    // Only when there is something to move.
    ...(here && vm?.files === "outside"
      ? [
          item(
            t("library.importFiles"),
            undefined,
            library.available ? on(library.importVm) : undefined,
          ),
        ]
      : []),
    ...(here && vm?.files === "loose"
      ? [item(t("library.tidyFiles"), undefined, whole(library.tidyVm))]
      : []),
    sep,
    item(
      m("removeFromLibrary"),
      undefined,
      whole((v) => actions.remove(v, false)),
    ),
    item(
      m("deleteFromDisk"),
      undefined,
      whole((v) => actions.remove(v, true)),
    ),
  ];

  return [
    item(m("openTab"), undefined, vm ? () => commands?.openTab(vm) : undefined),
    sep,
    sub(m("power"), vm ? power : undefined),
    sub(m("removable"), removable.length ? removable : undefined),
    sep,
    sub(
      m("sendKey"),
      vmConsole && hotkeys.length && !onlyLooks()
        ? hotkeys.map((h) =>
            item(hotkeyLabel(h, t), undefined, () => vmConsole.sendKeys(hotkeyKeys(h))),
          )
        : undefined,
    ),
    item(m("grab"), ["Ctrl", "G"], vmConsole && !onlyLooks() ? () => vmConsole.grab() : undefined),
    sep,
    item(
      m("snapshotManager"),
      undefined,
      vm?.template ? undefined : on((v) => commands?.snapshots(v)),
    ),
    ...(commands?.backups && here
      ? [item(m("backups"), undefined, vm?.template ? undefined : on(commands.backups))]
      : []),
    sub(m("manage"), vm ? manage : undefined),
    ...(commands?.files && here
      ? [item(m("files"), undefined, vm?.state === "running" ? on(commands.files) : undefined)]
      : []),
    ...(offered.length && here && commands?.pluginAction
      ? [sub(m("plugins"), vm ? offered : undefined)]
      : []),
    item(
      m("guestTools"),
      undefined,
      vm?.state === "running" ? on((v) => commands?.guestTools(v)) : undefined,
    ),
    sep,
    item(
      m("settings"),
      ["Ctrl", "D"],
      on((v) => commands?.settings(v)),
    ),
  ];
}
