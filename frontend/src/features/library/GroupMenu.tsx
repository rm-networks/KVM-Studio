import * as ContextMenu from "@radix-ui/react-context-menu";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  api,
  isEsxiId,
  isManagedId,
  isPeerId,
  isPluginId,
  type PowerAction,
} from "../../api/client";
import { MenuEntries } from "../../components/MenuEntries";
import { item, type MenuEntry, sep, sub } from "../../components/menuModel";
import { useNotifier } from "../../components/notifier";
import { onlyLooks, onlySomeVms } from "../../platform/viewer";
import { takesCopies, usePve } from "../pve/pveContext";
import { remoteAllows } from "../pve/pveMenu";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { vmAllows } from "../vm/power";
import { GroupDeleteDialog } from "./GroupDeleteDialog";
import { type GroupVm, InGroup, useSelection } from "./selectionContext";

const noFiles = (server: string) => isPluginId(server) || isManagedId(server);
const isPve = (server: string) => !isEsxiId(server) && !noFiles(server);

const ACTIONS = ["start", "shutdown", "reboot", "poweroff"] as const;

const nameOf = (vm: GroupVm) => ("local" in vm ? vm.local.name : vm.remote.vm.name);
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

  const servers = pve?.servers.filter(takesCopies) ?? [];
  const [first] = vms;
  const firstServer = first && "remote" in first ? first.remote.server.id : "";
  const copied = vms.filter(
    (vm) =>
      !("local" in vm ? isPeerId(vm.local.uuid) : noFiles(vm.remote.server.id)) &&
      !("remote" in vm && vm.remote.vm.container),
  );
  const moved = vms.flatMap((vm) => ("remote" in vm && vm.remote.vm.movable ? [vm.remote] : []));
  // Of one Proxmox VE server: they go to the same storage.
  const saved = vms.flatMap((vm) =>
    "remote" in vm && isPve(vm.remote.server.id) && vm.remote.server.id === firstServer
      ? [vm.remote]
      : [],
  );
  const erased = vms.filter((vm) => !("remote" in vm && noFiles(vm.remote.server.id)));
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
    ...(pve && saved.length === vms.length
      ? [item(t("serverBackups.menu"), undefined, () => pve.backup(saved))]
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
        <div>
          <InGroup.Provider value={true}>{children}</InGroup.Provider>
        </div>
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
