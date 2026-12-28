import type { TFunction } from "i18next";

import { isEsxiId, isPluginId, type PowerAction, type PveServer } from "../../api/client";
import { type MenuEntry, item, sep, sub } from "../../components/menuModel";
import { openLink } from "../../platform/links";
import { serverDoes } from "../plugins/pluginStore";
import { powerActions, powerAllowed } from "../vm/power";
import { copiesFrom, followed, type PveActions, type RemoteVm, webAddress } from "./pveContext";

/** A container has no pause, and stops as a whole. */
const CONTAINER_POWER = ["start", "shutdown", "reboot", "poweroff"] as const;

const PLUGIN_POWER = [
  "start",
  "resume",
  "pause",
  "shutdown",
  "reboot",
  "poweroff",
  "reset",
] as const;

/** A template never starts, there as here. */
export function remoteAllows({ server, vm }: RemoteVm, action: PowerAction): boolean {
  if (!serverDoes(server.id, action)) return false;
  // ESXi only suspends to disk.
  if (action === "pause" && isEsxiId(server.id)) return false;
  // Saved to disk by the server: starting it brings it back where it was.
  if (vm.state === "suspended") return action === "start";
  if (vm.container && !CONTAINER_POWER.some((a) => a === action)) return false;
  return !vm.template && powerAllowed(vm.state, action);
}

/** The VM menu, for a VM of a server. */
export function remoteMenu(remote: RemoteVm, pve: PveActions, t: TFunction): MenuEntry[] {
  const { server, vm } = remote;
  const off = vm.state === "shutoff";
  const esxi = isEsxiId(server.id);
  if (isPluginId(server.id))
    return [
      item(t("menu.openTab"), undefined, () => pve.openTab(remote)),
      sep,
      sub(
        t("menu.power"),
        PLUGIN_POWER.filter((action) => serverDoes(server.id, action)).map((action) =>
          item(
            t(`power.${action}`),
            undefined,
            remoteAllows(remote, action) ? () => pve.power(remote, action) : undefined,
          ),
        ),
      ),
    ];
  if (vm.container)
    return [
      item(t("menu.openTab"), undefined, () => pve.openTab(remote)),
      sep,
      sub(
        t("menu.power"),
        CONTAINER_POWER.map((action) =>
          item(
            t(`power.${action}`),
            undefined,
            remoteAllows(remote, action) ? () => pve.power(remote, action) : undefined,
          ),
        ),
      ),
      item(
        t("menu.snapshotManager"),
        undefined,
        vm.template ? undefined : () => pve.snapshots(remote),
      ),
      sub(t("menu.manage"), [
        item(t("pve.delete"), undefined, off ? () => pve.remove(remote) : undefined),
      ]),
      item(t("pve.openWeb"), undefined, () => openLink(webAddress(server, vm.vmid))),
    ];
  return [
    item(t("menu.openTab"), undefined, () => pve.openTab(remote)),
    sep,
    sub(t("menu.power"), [
      ...powerActions((a) => remoteAllows(remote, a))
        .filter((a) => !esxi || a !== "pause")
        .map((action) =>
          item(
            t(`power.${action}`),
            undefined,
            remoteAllows(remote, action) ? () => pve.power(remote, action) : undefined,
          ),
        ),
      item(
        t("pve.suspend"),
        undefined,
        vm.state === "running" ? () => pve.power(remote, "suspend") : undefined,
      ),
    ]),
    item(
      t("menu.snapshotManager"),
      undefined,
      vm.template ? undefined : () => pve.snapshots(remote),
    ),
    item(t("menu.files"), undefined, vm.state === "running" ? () => pve.files(remote) : undefined),
    ...(esxi
      ? [
          item(
            t("menu.text"),
            undefined,
            vm.state === "running" ? () => pve.text(remote) : undefined,
          ),
        ]
      : []),
    item(t("menu.guestTools"), undefined, vm.template ? undefined : () => pve.guestTools(remote)),
    sep,
    ...(copiesFrom(server)
      ? [
          item(
            t("pve.download"),
            undefined,
            off || (vm.state === "running" && followed(server))
              ? () => pve.download(remote)
              : undefined,
          ),
        ]
      : []),
    ...(copiesFrom(server) && pve.servers.some((s) => s.connected && s.id !== server.id)
      ? [
          item(
            t("pve.transfer"),
            undefined,
            off || (vm.state === "running" && followed(server))
              ? () => pve.copyTo([{ remote }])
              : undefined,
          ),
        ]
      : []),
    sub(t("menu.manage"), [
      ...(esxi ? [] : [item(t("menu.clone"), undefined, () => pve.clone(remote))]),
      ...(vm.movable ? [item(t("pve.migrate"), undefined, () => pve.migrate([remote]))] : []),
      ...(vm.template || esxi
        ? []
        : [item(t("menu.toTemplate"), undefined, off ? () => pve.toTemplate(remote) : undefined)]),
      // The server unlocks for root@pam alone.
      ...(esxi
        ? []
        : [
            sep,
            vm.lock
              ? item(t("pve.unlock"), undefined, () => pve.lock(remote, false))
              : item(t("pve.lock"), undefined, () => pve.lock(remote, true)),
            sep,
          ]),
      item(t("pve.delete"), undefined, off ? () => pve.remove(remote) : undefined),
    ]),
    item(t("pve.openWeb"), undefined, () => openLink(webAddress(server, vm.vmid))),
    sep,
    item(t("menu.settings"), ["Ctrl", "D"], () => pve.settings(remote)),
  ];
}

export function serverMenu(server: PveServer, pve: PveActions, t: TFunction): MenuEntry[] {
  return [
    ...(server.connected
      ? [
          item(t("menu.openTab"), undefined, () => pve.openServer(server)),
          ...(isPluginId(server.id)
            ? []
            : [item(t("menu.newVm"), undefined, () => pve.create(server))]),
          sep,
          item(t("pve.disconnect"), undefined, () => pve.disconnect(server)),
        ]
      : [item(t("pve.connectAgain"), undefined, () => pve.connect(server))]),
    ...(isPluginId(server.id)
      ? []
      : [item(t("pve.openWeb"), undefined, () => openLink(webAddress(server)))]),
    sep,
    item(t("menu.rename"), undefined, () => pve.rename(server)),
    item(t("pve.forget"), undefined, () => pve.forget(server)),
  ];
}
