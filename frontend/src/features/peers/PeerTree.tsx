import { type DragEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { ChevronDown, ChevronRight, Template, Monitor, Computer } from "../../icons";
import { peerScope, type PeerInfo, type VmSummary } from "../../api/client";
import type { MenuEntry } from "../../components/menuModel";
import { DRAG_TYPE, PEER_TYPE, SERVER_TYPE } from "../library/drag";
import { GroupMenu } from "../library/GroupMenu";
import { useSelection } from "../library/selectionContext";
import { LockMark } from "../library/LockMark";
import { RowMenu } from "../library/RowMenu";
import { StateDot } from "../library/StateDot";
import { onRowKey } from "../library/treeKeys";
import { VmContextMenu } from "../library/VmContextMenu";
import { shownName } from "../pve/address";
import { SilentNote } from "../pve/SilentNote";
import { useResourcesLine } from "../vm/vmResources";
import { peerMenu, usePeersContext } from "./peersContext";

interface Props {
  /** VMs of this computer, which can be dropped on another one. */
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
  onOpen: (uuid: string, name: string) => void;
}

/** The other KVM Studio and their VMs, under the servers in the library. */
export function PeerTree({
  localVms,
  active,
  query,
  runningOnly,
  only,
  depth,
  menu,
  onOpen,
}: Props) {
  const { t } = useTranslation();
  const resources = useResourcesLine();
  const selection = useSelection();
  const peers = usePeersContext();
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  const [dropOn, setDropOn] = useState<string | null>(null);
  const shown = peers?.peers.filter((peer) => only.has(peer.id)) ?? [];
  if (!peers || shown.length === 0) return null;
  // A VM dropped on another computer is copied there.
  const dropProps = (peer: PeerInfo) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(DRAG_TYPE)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      setDropOn(peer.id);
    },
    onDragLeave: () => setDropOn((id) => (id === peer.id ? null : id)),
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setDropOn(null);
      const vm = localVms?.find((v) => v.uuid === e.dataTransfer.getData(DRAG_TYPE));
      if (vm) peers.upload(vm, peer);
    },
  });
  const wanted = query.trim().toLowerCase();

  return (
    <ul className="tree" role="tree" aria-label={t("peers.title")}>
      {shown.map((peer) => {
        const known = peers.vms.get(peer.id);
        const open = peer.connected && !closed.has(peer.id);
        const vms = (known ?? []).filter(
          (vm) =>
            (!wanted || vm.name.toLowerCase().includes(wanted)) &&
            (!runningOnly || vm.state === "running"),
        );
        const toggle = () => {
          if (!peer.connected) {
            peers.connect(peer);
            return;
          }
          const next = new Set(closed);
          if (!next.delete(peer.id)) next.add(peer.id);
          setClosed(next);
        };
        const id = peerScope(peer.id);
        const here = id === active;
        const show = () => (peer.connected ? onOpen(id, shownName(peer)) : peers.connect(peer));
        const silent = peer.connected && peers.away.has(peer.id);
        const state = !peer.connected
          ? ` (${t("pve.disconnected")})`
          : silent
            ? ` (${t("pve.silent")})`
            : "";
        return (
          <li key={peer.id} role="none">
            <RowMenu entries={[...peerMenu(peer, peers, t), ...menu(peer.id)]}>
              <div
                className={["tree-row", here && "selected", dropOn === peer.id && "drop-target"]
                  .filter(Boolean)
                  .join(" ")}
                {...(peer.connected ? dropProps(peer) : {})}
                role="treeitem"
                aria-level={depth + 1}
                aria-expanded={open}
                aria-selected={here}
                tabIndex={0}
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData(SERVER_TYPE, peer.id);
                  e.dataTransfer.effectAllowed = "move";
                }}
                style={{ paddingLeft: 4 + depth * 16 }}
                title={`${t("peers.kind")}, ${peer.host}:${peer.port}${state}`}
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
                <Computer className="tree-icon" />
                <span className="tree-label">
                  {shownName(peer)}
                  {state}
                </span>
              </div>
            </RowMenu>
            {open && silent && <SilentNote since={peers.away.get(peer.id) ?? null} />}
            {open && (
              <ul role="group">
                {vms.map((vm) => {
                  const show = () => onOpen(vm.uuid, vm.name);
                  const here = vm.uuid === active || selection.has(vm.uuid);
                  return (
                    <li key={vm.uuid} role="none">
                      <GroupMenu id={vm.uuid}>
                        <VmContextMenu vm={vm}>
                          <div
                            className={here ? "tree-row selected" : "tree-row"}
                            role="treeitem"
                            aria-level={depth + 2}
                            aria-selected={here}
                            tabIndex={0}
                            draggable={vm.state === "shutoff" && !vm.template}
                            onDragStart={(e) => {
                              e.dataTransfer.setData(PEER_TYPE, vm.uuid);
                              e.dataTransfer.effectAllowed = "copy";
                            }}
                            style={{ paddingLeft: 38 + depth * 16 }}
                            title={`${vm.name}, ${shownName(peer)} (${t(vm.template ? "template.label" : `state.${vm.state}`)})${resources(vm)}`}
                            onClick={(e) => !selection.click(e, vm.uuid) && show()}
                            onKeyDown={(e) => onRowKey(e, show)}
                          >
                            <span className="tree-icon tree-vm-icon">
                              {vm.template ? (
                                <Template />
                              ) : (
                                <>
                                  <Monitor />
                                  <StateDot state={vm.state} />
                                </>
                              )}
                            </span>
                            <LockMark lock={vm.lock} />
                            <span className="tree-label">{vm.name}</span>
                          </div>
                        </VmContextMenu>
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
