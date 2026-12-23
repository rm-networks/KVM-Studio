import * as ContextMenu from "@radix-ui/react-context-menu";
import { ChevronDown, ChevronRight, LayoutTemplate, Monitor, Server } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { MenuEntries } from "../../components/MenuEntries";
import type { MenuEntry } from "../../components/menuModel";
import { StateDot } from "../library/StateDot";
import { remoteTab, serverTab, usePve } from "./pveContext";
import { remoteMenu, serverMenu } from "./pveMenu";

interface Props {
  /** Id of the active tab: its VM is the selected one. */
  active: string;
  query: string;
  runningOnly: boolean;
}

function RowMenu({ entries, children }: { entries: MenuEntry[]; children: ReactNode }) {
  return (
    <ContextMenu.Root>
      <ContextMenu.Trigger asChild>{children}</ContextMenu.Trigger>
      <ContextMenu.Portal>
        <ContextMenu.Content className="menu">
          <MenuEntries entries={entries} kind="context" />
        </ContextMenu.Content>
      </ContextMenu.Portal>
    </ContextMenu.Root>
  );
}

/** Enter and Space act like a click; the arrows go from row to row. */
function onRowKey(e: KeyboardEvent<HTMLElement>, act: () => void) {
  if (e.key === "Enter" || e.key === " ") act();
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    const rows = [
      ...(e.currentTarget.closest("ul")?.querySelectorAll<HTMLElement>("[tabindex]") ?? []),
    ];
    rows[rows.indexOf(e.currentTarget) + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
  } else return;
  e.preventDefault();
}

/** The Proxmox VE servers and their VMs, under this computer in the library. */
export function PveTree({ active, query, runningOnly }: Props) {
  const { t } = useTranslation();
  const pve = usePve();
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  if (!pve || pve.servers.length === 0) return null;
  const wanted = query.trim().toLowerCase();

  return (
    <ul className="tree" role="tree" aria-label={t("pve.servers")}>
      {pve.servers.map((server) => {
        const known = pve.vms.get(server.id);
        const open = server.connected && !closed.has(server.id);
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
        const state = server.connected ? "" : ` (${t("pve.disconnected")})`;
        return (
          <li key={server.id} role="none">
            <RowMenu entries={serverMenu(server, pve, t)}>
              <div
                className={here ? "tree-row selected" : "tree-row"}
                role="treeitem"
                aria-level={1}
                aria-expanded={open}
                aria-selected={here}
                tabIndex={0}
                style={{ paddingLeft: 4 }}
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
                  {server.host}
                  {state}
                </span>
              </div>
            </RowMenu>
            {open && (
              <ul role="group">
                {vms.map((vm) => {
                  const remote = { server, vm };
                  const id = remoteTab(server.id, vm.vmid);
                  const show = () => pve.openTab(remote);
                  return (
                    <li key={vm.vmid} role="none">
                      <RowMenu entries={remoteMenu(remote, pve, t)}>
                        <div
                          className={id === active ? "tree-row selected" : "tree-row"}
                          role="treeitem"
                          aria-level={2}
                          aria-selected={id === active}
                          tabIndex={0}
                          style={{ paddingLeft: 38 }}
                          title={`${vm.name}, VM ${vm.vmid}, ${vm.node} (${t(vm.template ? "template.label" : `state.${vm.state}`)})`}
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
                      </RowMenu>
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
