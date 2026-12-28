import { type DragEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { Box, ChevronDown, ChevronRight, Template, Monitor, Server } from "../../icons";
import { isManagedId, isPluginId, type PveServer, type VmSummary } from "../../api/client";
import type { MenuEntry } from "../../components/menuModel";
import { carriesFiles, takesFiles } from "../../platform/hostFiles";
import { DRAG_TYPE, REMOTE_TYPE, SERVER_TYPE } from "../library/drag";
import { GroupMenu } from "../library/GroupMenu";
import { useSelection } from "../library/selectionContext";
import { StateDot } from "../library/StateDot";
import { onRowKey } from "../library/treeKeys";
import { RowMenu } from "../library/RowMenu";
import { useResourcesLine } from "../vm/vmResources";
import { LockMark } from "../library/LockMark";
import { shownName } from "./address";
import { SilentNote } from "./SilentNote";
import { TagDots } from "./Tags";
import { copiesFrom, findRemote, remoteTab, serverTab, usePve } from "./pveContext";
import { remoteMenu, serverMenu } from "./pveMenu";

interface Props {
  /** VMs of this computer, which can be dropped on a server. */
  localVms: VmSummary[] | null;
  /** Id of the active tab: its VM is the selected one. */
  active: string;
  query: string;
  runningOnly: boolean;
  /** The servers shown: those of a folder of the library. */
  only: ReadonlySet<string>;
  /** How deep that folder puts them. */
  depth: number;
  /** What the library adds to the menu of a server. */
  menu: (id: string) => MenuEntry[];
}

/** The Proxmox VE servers and their VMs, under this computer in the library. */
export function PveTree({ localVms, active, query, runningOnly, only, depth, menu }: Props) {
  const { t } = useTranslation();
  const pve = usePve();
  const resources = useResourcesLine();
  const selection = useSelection();
  const [dropOn, setDropOn] = useState<string | null>(null);
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  const shown = pve?.servers.filter((server) => only.has(server.id)) ?? [];
  if (!pve || shown.length === 0) return null;
  const files = (server: PveServer) =>
    takesFiles(
      (paths) => pve.sendFiles(server, paths),
      (over) => setDropOn(over ? server.id : null),
    );
  // A VM dropped on a server is copied there; a file goes to its storage, or into a VM.
  const dropProps = (server: PveServer) => ({
    onDragOver: (e: DragEvent) => {
      const { types } = e.dataTransfer;
      if (carriesFiles(e) && !isPluginId(server.id) && !isManagedId(server.id)) {
        files(server).onDragOver(e);
        return;
      }
      if (isManagedId(server.id)) return;
      if (!types.includes(DRAG_TYPE) && !types.includes(REMOTE_TYPE)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      setDropOn(server.id);
    },
    onDragLeave: () => setDropOn((id) => (id === server.id ? null : id)),
    onDrop: (e: DragEvent) => {
      if (carriesFiles(e)) {
        files(server).onDrop(e);
        return;
      }
      e.preventDefault();
      setDropOn(null);
      if (isManagedId(server.id)) return;
      const remote = findRemote(pve, e.dataTransfer.getData(REMOTE_TYPE));
      const local = localVms?.find((vm) => vm.uuid === e.dataTransfer.getData(DRAG_TYPE));
      if (remote && remote.server.id !== server.id) pve.copyTo([{ remote }], server);
      else if (local) pve.copyTo([{ local }], server);
    },
  });
  const wanted = query.trim().toLowerCase();

  return (
    <ul className="tree" role="tree" aria-label={t("pve.servers")}>
      {shown.map((server) => {
        const known = pve.vms.get(server.id);
        // The servers of a manager are listed beside it.
        const open = server.connected && server.manager !== "pdm" && !closed.has(server.id);
        const vms = (known ?? []).filter(
          (vm) =>
            (!wanted || vm.name.toLowerCase().includes(wanted) || `${vm.vmid}` === wanted) &&
            (!runningOnly || vm.state === "running"),
        );
        const toggle = () => {
          if (!server.connected) {
            pve.connect(server);
            return;
          }
          const next = new Set(closed);
          if (!next.delete(server.id)) next.add(server.id);
          setClosed(next);
        };
        const here = serverTab(server.id) === active;
        const show = () => (server.connected ? pve.openServer(server) : pve.connect(server));
        const silent = server.connected && pve.away.has(server.id);
        const state = !server.connected
          ? ` (${t("pve.disconnected")})`
          : silent
            ? ` (${t("pve.silent")})`
            : "";
        return (
          <li key={server.id} role="none">
            <RowMenu entries={[...serverMenu(server, pve, t), ...menu(server.id)]}>
              <div
                className={["tree-row", here && "selected", dropOn === server.id && "drop-target"]
                  .filter(Boolean)
                  .join(" ")}
                {...(server.connected ? dropProps(server) : {})}
                role="treeitem"
                aria-level={depth + 1}
                aria-expanded={open}
                aria-selected={here}
                tabIndex={0}
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData(SERVER_TYPE, server.id);
                  e.dataTransfer.effectAllowed = "move";
                }}
                style={{ paddingLeft: 4 + depth * 16 }}
                title={`${server.username} @ ${server.host}:${server.port}${state}`}
                onClick={show}
                onKeyDown={(e) => onRowKey(e, show)}
              >
                <span
                  className="tree-twisty"
                  onClick={(e) => {
                    e.stopPropagation();
                    toggle();
                  }}
                >
                  {open ? <ChevronDown /> : <ChevronRight />}
                </span>
                <Server className="tree-icon" />
                <span className="tree-label">
                  {shownName(server)}
                  {state}
                </span>
              </div>
            </RowMenu>
            {open && silent && <SilentNote since={pve.away.get(server.id) ?? null} />}
            {open && (
              <ul role="group">
                {vms.map((vm) => {
                  const remote = { server, vm };
                  const id = remoteTab(server.id, vm.vmid);
                  const show = () => pve.openTab(remote);
                  return (
                    <li key={vm.vmid} role="none">
                      <GroupMenu id={id}>
                        <RowMenu entries={remoteMenu(remote, pve, t)}>
                          <div
                            className={[
                              "tree-row",
                              (id === active || selection.has(id)) && "selected",
                              dropOn === id && "drop-target",
                            ]
                              .filter(Boolean)
                              .join(" ")}
                            {...(vm.state === "running" && !vm.container && !isManagedId(server.id)
                              ? takesFiles(
                                  (paths) => pve.files(remote, paths ?? []),
                                  (over) => setDropOn(over ? id : null),
                                )
                              : {})}
                            role="treeitem"
                            aria-level={depth + 2}
                            aria-selected={id === active || selection.has(id)}
                            tabIndex={0}
                            draggable={copiesFrom(server) && !vm.container}
                            onDragStart={(e) => {
                              e.dataTransfer.setData(REMOTE_TYPE, id);
                              e.dataTransfer.effectAllowed = "copy";
                            }}
                            style={{ paddingLeft: 38 + depth * 16 }}
                            title={`${vm.name}, ${vm.container ? t("pve.container") : "VM"} ${vm.vmid}, ${vm.node} (${t(vm.template ? "template.label" : `state.${vm.state}`)})${resources(vm)}`}
                            onClick={(e) => !selection.click(e, id) && show()}
                            onKeyDown={(e) => onRowKey(e, show)}
                          >
                            <span className="tree-icon tree-vm-icon">
                              {vm.template ? (
                                <Template />
                              ) : (
                                <>
                                  {vm.container ? <Box /> : <Monitor />}
                                  <StateDot state={vm.state} />
                                </>
                              )}
                            </span>
                            <LockMark lock={vm.lock} />
                            <span className="tree-label">{vm.name}</span>
                            <TagDots tags={vm.tags} />
                          </div>
                        </RowMenu>
                      </GroupMenu>
                    </li>
                  );
                })}
                {vms.length === 0 && (
                  <li className="tree-empty">
                    {t(
                      !known
                        ? "library.loading"
                        : known.length
                          ? "library.noMatch"
                          : "library.empty",
                    )}
                  </li>
                )}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}
