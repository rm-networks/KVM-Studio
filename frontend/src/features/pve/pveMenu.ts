import type { TFunction } from "i18next";

import type { PowerAction, PveServer } from "../../api/client";
import { type MenuEntry, item, sep, sub } from "../../components/menuModel";
import { openLink } from "../../platform/links";
import { features } from "../../platform/features";
import { powerActions, powerAllowed } from "../vm/power";
import { type PveActions, type RemoteVm, webAddress } from "./pveContext";

/** A template never starts, there as here. */
export function remoteAllows({ vm }: RemoteVm, action: PowerAction): boolean {
  // Saved to disk by the server: starting it brings it back where it was.
  if (vm.state === "suspended") return action === "start";
  return !vm.template && powerAllowed(vm.state, action);
}

/** The VM menu, for a VM of a server. */
export function remoteMenu(remote: RemoteVm, pve: PveActions, t: TFunction): MenuEntry[] {
  const { server, vm } = remote;
  const off = vm.state === "shutoff";
  return [
    item(t("menu.openTab"), undefined, () => pve.openTab(remote)),
    sep,
    sub(t("menu.power"), [
      ...powerActions((a) => remoteAllows(remote, a)).map((action) =>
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
    sep,
    ...(features().remote_disk_copy
      ? [item(t("pve.download"), undefined, off ? () => pve.download(remote) : undefined)]
      : []),
    ...(features().remote_disk_copy && pve.servers.some((s) => s.connected && s.id !== server.id)
      ? [item(t("pve.transfer"), undefined, off ? () => pve.copyTo({ remote }) : undefined)]
      : []),
    sub(t("menu.manage"), [
      item(t("menu.clone"), undefined, () => pve.clone(remote)),
      ...(vm.template
        ? []
        : [item(t("menu.toTemplate"), undefined, off ? () => pve.toTemplate(remote) : undefined)]),
      sep,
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
          item(t("menu.newVm"), undefined, () => pve.create(server)),
          sep,
          item(t("pve.disconnect"), undefined, () => pve.disconnect(server)),
        ]
      : [item(t("pve.connectAgain"), undefined, () => pve.connect(server))]),
    item(t("pve.openWeb"), undefined, () => openLink(webAddress(server))),
    sep,
    item(t("pve.forget"), undefined, () => pve.forget(server)),
  ];
}
