import type { TFunction } from "i18next";

import type { PowerAction, PveServer } from "../../api/client";
import { type MenuEntry, item, sep, sub } from "../../components/menuModel";
import { openLink } from "../../platform/links";
import { features } from "../../platform/features";
import { POWER_ACTIONS, powerAllowed } from "../vm/power";
import { type PveActions, type RemoteVm, webAddress } from "./pveContext";

/** A template never starts, there as here. */
export function remoteAllows({ vm }: RemoteVm, action: PowerAction): boolean {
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
      ...POWER_ACTIONS.map((action) =>
        item(
          t(`power.${action}`),
          undefined,
          remoteAllows(remote, action) ? () => pve.power(remote, action) : undefined,
        ),
      ),
      ...(vm.state === "paused"
        ? [item(t("pve.resume"), undefined, () => pve.power(remote, "resume"))]
        : []),
    ]),
    sep,
    ...(features().remote_disk_copy
      ? [item(t("pve.download"), undefined, off ? () => pve.download(remote) : undefined)]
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
