import * as ContextMenu from "@radix-ui/react-context-menu";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, isPeerId, isPluginId, type PowerAction } from "../../api/client";
import { MenuEntries } from "../../components/MenuEntries";
import { item, type MenuEntry, sep, sub } from "../../components/menuModel";
import { useNotifier } from "../../components/notifier";
import { onlyLooks, onlySomeVms } from "../../platform/viewer";
import { usePve } from "../pve/pveContext";
import { remoteAllows } from "../pve/pveMenu";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { vmAllows } from "../vm/power";
import { GroupDeleteDialog } from "./GroupDeleteDialog";
import { type GroupVm, useSelection } from "./selectionContext";

const ACTIONS = ["start", "shutdown", "reboot", "poweroff"] as const;

export const nameOf = (vm: GroupVm) => ("local" in vm ? vm.local.name : vm.remote.vm.name);
const allows = (vm: GroupVm, action: PowerAction) =>
  "local" in vm ? vmAllows(vm.local, action) : remoteAllows(vm.remote, action);

/** Around a VM of the library: when it is one of several selected, the menu is about all of them. */
export function GroupMenu({ id, children }: { id: string; children: ReactNode }) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const pve = usePve();
  const selection = useSelection();
  const [asked, setAsked] = useState<{ kind: "delete" | "poweroff"; vms: GroupVm[] } | null>(null);
  const vms = selection.of(id);

  const power = async (group: GroupVm[], action: PowerAction) => {
    const work = group.map((vm) =>
      ("local" in vm
        ? api.power(vm.local.uuid, action)
        : api.pvePower(vm.remote.server.id, vm.remote.vm.vmid, action)
      ).catch((err: unknown) =>
        notifyError(t("actions.failed", { action: t(`power.${action}`), name: nameOf(vm) }), err),
      ),
    );
    await Promise.all(work);
    pve?.refresh();
  };
  const dialog =
    asked?.kind === "delete" ? (
      <GroupDeleteDialog
        vms={asked.vms}
        onClose={() => {
          setAsked(null);
          pve?.refresh();
        }}
      />
    ) : asked ? (
      <ConfirmDialog
        title={t("power.poweroff")}
        message={t("group.poweroffConfirm", { names: asked.vms.map(nameOf).join(", ") })}
        confirmLabel={t("power.poweroff")}
        danger
        onCancel={() => setAsked(null)}
        onConfirm={() => {
          setAsked(null);
          void power(asked.vms, "poweroff");
        }}
      />
    ) : null;
  if (vms.length === 0)
    return (
      <>
        {children}
        {dialog}
      </>
    );

  const servers = pve?.servers.filter((s) => s.connected && !isPluginId(s.id)) ?? [];
  const copied = vms.filter(
    (vm) =>
      !("local" in vm ? isPeerId(vm.local.uuid) : isPluginId(vm.remote.server.id)) &&
      !("remote" in vm && vm.remote.vm.container),
  );
  const moved = vms.flatMap((vm) => ("remote" in vm && vm.remote.vm.movable ? [vm.remote] : []));
  const erased = vms.filter((vm) => !("remote" in vm && isPluginId(vm.remote.server.id)));
  const entries: MenuEntry[] = [
    sub(
      t("menu.power"),
      ACTIONS.map((action) => {
        const those = vms.filter((vm) => allows(vm, action));
        return item(
          t("group.some", { action: t(`power.${action}`), count: those.length }),
          undefined,
          those.length === 0
            ? undefined
            : () =>
                action === "poweroff"
                  ? setAsked({ kind: "poweroff", vms: those })
                  : void power(those, action),
        );
      }),
    ),
    ...(pve
      ? [
          item(
            t("group.migrate"),
            undefined,
            copied.length && servers.length && copied.length === vms.length
              ? () => pve.copyTo(copied)
              : undefined,
          ),
          ...(moved.length
            ? [
                item(
                  t("pve.migrate"),
                  undefined,
                  moved.length === vms.length ? () => pve.migrate(moved) : undefined,
                ),
              ]
            : []),
        ]
      : []),
    sep,
    item(
      t("group.delete"),
      undefined,
      onlyLooks() || onlySomeVms() || erased.length !== vms.length
        ? undefined
        : () => setAsked({ kind: "delete", vms: erased }),
    ),
    sep,
    item(t("group.clear"), undefined, selection.clear),
  ];
  return (
    <ContextMenu.Root>
      <ContextMenu.Trigger asChild>
        <div>{children}</div>
      </ContextMenu.Trigger>
      <ContextMenu.Portal>
        <ContextMenu.Content className="menu">
          <ContextMenu.Label className="menu-group-label">
            {t("group.count", { count: vms.length })}
          </ContextMenu.Label>
          <MenuEntries entries={entries} kind="context" />
        </ContextMenu.Content>
      </ContextMenu.Portal>
      {dialog}
    </ContextMenu.Root>
  );
}
