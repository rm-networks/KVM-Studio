import {
  ChevronDown,
  ChevronRight,
  LayoutTemplate,
  Monitor,
  MonitorSmartphone,
} from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { RowMenu } from "../library/RowMenu";
import { StateDot } from "../library/StateDot";
import { onRowKey } from "../library/treeKeys";
import { VmContextMenu } from "../library/VmContextMenu";
import { SilentNote } from "../pve/SilentNote";
import { peerMenu, usePeersContext } from "./peersContext";

interface Props {
  /** Id of the active tab: its VM is the selected one. */
  active: string;
  query: string;
  runningOnly: boolean;
  onOpen: (uuid: string, name: string) => void;
}

/** The other KVM Studio and their VMs, under the servers in the library. */
export function PeerTree({ active, query, runningOnly, onOpen }: Props) {
  const { t } = useTranslation();
  const peers = usePeersContext();
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  if (!peers || peers.peers.length === 0) return null;
  const wanted = query.trim().toLowerCase();

  return (
    <ul className="tree" role="tree" aria-label={t("peers.title")}>
      {peers.peers.map((peer) => {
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
        const silent = peer.connected && peers.away.has(peer.id);
        const state = !peer.connected
          ? ` (${t("pve.disconnected")})`
          : silent
            ? ` (${t("pve.silent")})`
            : "";
        return (
          <li key={peer.id} role="none">
            <RowMenu entries={peerMenu(peer, peers, t)}>
              <div
                className="tree-row"
                role="treeitem"
                aria-level={1}
                aria-expanded={open}
                tabIndex={0}
                style={{ paddingLeft: 4 }}
                title={`${t("peers.kind")}, ${peer.host}:${peer.port}${state}`}
                onClick={toggle}
                onKeyDown={(e) => onRowKey(e, toggle)}
              >
                <span className="tree-twisty">{open ? <ChevronDown /> : <ChevronRight />}</span>
                <MonitorSmartphone className="tree-icon" />
                <span className="tree-label">
                  {peer.host}
                  {state}
                </span>
              </div>
            </RowMenu>
            {open && silent && <SilentNote since={peers.away.get(peer.id) ?? null} />}
            {open && (
              <ul role="group">
                {vms.map((vm) => {
                  const show = () => onOpen(vm.uuid, vm.name);
                  const here = vm.uuid === active;
                  return (
                    <li key={vm.uuid} role="none">
                      <VmContextMenu vm={vm}>
                        <div
                          className={here ? "tree-row selected" : "tree-row"}
                          role="treeitem"
                          aria-level={2}
                          aria-selected={here}
                          tabIndex={0}
                          style={{ paddingLeft: 38 }}
                          title={`${vm.name}, ${peer.host} (${t(vm.template ? "template.label" : `state.${vm.state}`)})`}
                          onClick={show}
                          onKeyDown={(e) => onRowKey(e, show)}
                        >
                          <span className="tree-icon tree-vm-icon">
                            {vm.template ? (
                              <LayoutTemplate />
                            ) : (
                              <>
                                <Monitor />
                                <StateDot state={vm.state} />
                              </>
                            )}
                          </span>
                          <span className="tree-label">{vm.name}</span>
                        </div>
                      </VmContextMenu>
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
