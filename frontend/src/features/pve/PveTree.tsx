import { type DragEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  Box,
  Center,
  ChevronDown,
  ChevronRight,
  Datacenter,
  Monitor,
  Server,
  Template,
} from "../../icons";
import {
  isManagedId,
  isPluginId,
  type PveServer,
  type PveVm,
  type VmSummary,
} from "../../api/client";
import { type MenuEntry, item } from "../../components/menuModel";
import { carriesFiles, takesFiles } from "../../platform/hostFiles";
import { DRAG_TYPE, REMOTE_TYPE, SERVER_TYPE } from "../library/drag";
import type { Folds } from "../library/folds";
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
import {
  alsoManaged,
  copiesFrom,
  findRemote,
  remoteTab,
  serverTab,
  twin,
  usePve,
} from "./pveContext";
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
  folds: Folds;
}

const ICONS = { "": Server, vcenter: Center, pdm: Datacenter } as const;

/** The Proxmox VE servers and their VMs, under this computer in the library. */
export function PveTree({ localVms, active, query, runningOnly, only, depth, menu, folds }: Props) {
  const { t } = useTranslation();
  const pve = usePve();
  const resources = useResourcesLine();
  const selection = useSelection();
  const [dropOn, setDropOn] = useState<string | null>(null);
  const shown = pve?.servers.filter((server) => only.has(server.id)) ?? [];
  if (!pve || shown.length === 0) return null;
  const files = (server: PveServer) =>
    takesFiles(
      (paths) => pve.sendFiles(server, paths),
      (over) => setDropOn(over ? server.id : null),
    );
  // A VM dropped on a server is copied there; a file goes to its storage, or into a VM.
  const dropProps = (server: PveServer, row = server.id) => ({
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
      setDropOn(row);
    },
    onDragLeave: () => setDropOn((id) => (id === row ? null : id)),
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
  const matches = (text: string) => text.toLowerCase().includes(wanted);
  /** Those of a list that are looked for; all of them under a name that is. */
  const looked = (vms: PveVm[], named: boolean) =>
    vms.filter(
      (vm) =>
        (!wanted || named || matches(vm.name) || `${vm.vmid}` === wanted) &&
        (!runningOnly || vm.state === "running"),
    );
  const isOpen = (node: string) => wanted !== "" || !folds.isClosed(node);
  const under = (manager: PveServer) => pve.servers.filter((s) => s.through === manager.id);
  const twisty = (open: boolean, toggle: () => void) => (
    <span
      className="tree-twisty"
      onClick={(e) => {
        e.stopPropagation();
        toggle();
      }}
    >
      {open ? <ChevronDown /> : <ChevronRight />}
    </span>
  );

  const vmRow = (server: PveServer, vm: PveVm, depth: number) => {
    const remote = { server, vm };
    const id = remoteTab(server.id, vm.vmid);
    const show = () => pve.openTab(remote);
    const here = id === active || selection.has(id);
    return (
      <li key={vm.vmid} role="none">
        <GroupMenu id={id}>
          <RowMenu entries={remoteMenu(remote, pve, t)}>
            <div
              className={["tree-row", here && "selected", dropOn === id && "drop-target"]
                .filter(Boolean)
                .join(" ")}
              {...(vm.state === "running" && !vm.container && !isManagedId(server.id)
                ? takesFiles(
                    (paths) => pve.files(remote, paths ?? []),
                    (over) => setDropOn(over ? id : null),
                  )
                : {})}
              role="treeitem"
              aria-level={depth + 1}
              aria-selected={here}
              tabIndex={0}
              draggable={copiesFrom(server) && !vm.container}
              onDragStart={(e) => {
                e.dataTransfer.setData(REMOTE_TYPE, id);
                e.dataTransfer.effectAllowed = "copy";
              }}
              style={{ paddingLeft: 22 + depth * 16 }}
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
  };

  const note = (key: string, depth: number) => (
    <li key="none" className="tree-empty" style={{ paddingLeft: 24 + depth * 16 }}>
      {t(key)}
    </li>
  );
  const vmRows = (server: PveServer, vms: PveVm[], all: PveVm[] | undefined, depth: number) =>
    vms.length > 0
      ? vms.map((vm) => vmRow(server, vm, depth))
      : !all && pve.away.has(server.id)
        ? null // its row says that it does not answer
        : note(!all ? "library.loading" : all.length ? "library.noMatch" : "library.empty", depth);

  /** A host of a vCenter server, with its VMs. */
  const hostRow = (server: PveServer, host: string, known: PveVm[] | undefined, depth: number) => {
    const node = `${server.id}/${host}`;
    const all = known?.filter((vm) => vm.node === host);
    const vms = looked(all ?? [], matches(host) || matches(shownName(server)));
    if (wanted && vms.length === 0 && !matches(host)) return null;
    const open = server.connected && isOpen(node);
    const show = () => (server.connected ? pve.openServer(server, host) : pve.connect(server));
    const toggle = () => (server.connected ? folds.toggle(node) : pve.connect(server));
    const lost = !server.connected || pve.away.has(server.id);
    const other = twin([host], pve.servers);
    return (
      <li key={host} role="none">
        <RowMenu
          entries={
            server.connected
              ? [item(t("menu.openTab"), undefined, show)]
              : [item(t("pve.connectAgain"), undefined, show)]
          }
        >
          <div
            className={["tree-row", lost && "away", dropOn === node && "drop-target"]
              .filter(Boolean)
              .join(" ")}
            {...(server.connected ? dropProps(server, node) : {})}
            role="treeitem"
            aria-level={depth + 1}
            aria-expanded={open}
            aria-selected={false}
            tabIndex={0}
            style={{ paddingLeft: 4 + depth * 16 }}
            title={`${host}, ${t("pve.via", { host: shownName(server) })}`}
            onClick={show}
            onKeyDown={(e) => onRowKey(e, show)}
          >
            {twisty(open, toggle)}
            <Server className="tree-icon" />
            <span className="tree-label">
              {host}
              {other && ` (${t("pve.via", { host: shownName(server) })})`}
            </span>
          </div>
        </RowMenu>
        {open && <ul role="group">{vmRows(server, vms, all, depth + 1)}</ul>}
      </li>
    );
  };

  const serverRow = (server: PveServer, depth: number): ReactNode => {
    const manager = pve.servers.find((s) => s.id === server.through);
    const known = pve.vms.get(server.id);
    const named =
      matches(shownName(server)) || (manager !== undefined && matches(shownName(manager)));
    const vms = looked(known ?? [], named);
    // Under a manager, only the servers where something is found.
    if (manager && wanted && !named && vms.length === 0) return null;
    // Those of a manager stay in sight without it.
    const leads = server.manager !== "";
    const open = (server.connected || leads) && isOpen(server.id);
    const toggle = () =>
      server.connected || leads ? folds.toggle(server.id) : pve.connect(manager ?? server);
    const here = serverTab(server.id) === active;
    const show = () => (server.connected ? pve.openServer(server) : pve.connect(manager ?? server));
    const servers = server.manager === "pdm" ? under(server) : [];
    const hosts =
      server.manager === "vcenter"
        ? [...new Set([...server.hosts, ...(known ?? []).map((vm) => vm.node)])]
        : [];
    const silent =
      server.connected &&
      (pve.away.has(server.id) || (servers.length > 0 && servers.every((s) => pve.away.has(s.id))));
    const said = [
      ...(manager && twin(server.hosts, pve.servers)
        ? [t("pve.via", { host: shownName(manager) })]
        : []),
      ...(!leads && !manager && alsoManaged(server, pve.servers) ? [t("pve.direct")] : []),
      // The row of the manager says it for those below.
      ...(!server.connected && !manager ? [t("pve.disconnected")] : []),
      ...(silent && !manager ? [t("pve.silent")] : []),
    ];
    const state = said.length ? ` (${said.join(", ")})` : "";
    const lost = manager !== undefined && (!server.connected || silent);
    const Icon = ICONS[server.manager || ""];
    const found = hosts.map((host) => hostRow(server, host, known, depth + 1)).filter(Boolean);
    return (
      <li key={server.id} role="none">
        <RowMenu
          entries={
            manager && !server.connected
              ? [item(t("pve.connectAgain"), undefined, show)]
              : [...serverMenu(server, pve, t), ...(manager ? [] : menu(server.id))]
          }
        >
          <div
            className={[
              "tree-row",
              here && "selected",
              lost && "away",
              dropOn === server.id && "drop-target",
            ]
              .filter(Boolean)
              .join(" ")}
            {...(server.connected ? dropProps(server) : {})}
            role="treeitem"
            aria-level={depth + 1}
            aria-expanded={open}
            aria-selected={here}
            tabIndex={0}
            draggable={!manager}
            onDragStart={(e) => {
              e.dataTransfer.setData(SERVER_TYPE, server.id);
              e.dataTransfer.effectAllowed = "move";
            }}
            style={{ paddingLeft: 4 + depth * 16 }}
            title={`${server.username} @ ${server.host}:${server.port}${state}`}
            onClick={show}
            onKeyDown={(e) => onRowKey(e, show)}
          >
            {twisty(open, toggle)}
            <Icon className="tree-icon" />
            <span className="tree-label">
              {shownName(server)}
              {state}
            </span>
          </div>
        </RowMenu>
        {open && silent && !manager && <SilentNote since={pve.away.get(server.id) ?? null} />}
        {open && server.manager === "pdm" && (
          <ul role="group">
            {servers.map((s) => serverRow(s, depth + 1))}
            {servers.length === 0 && server.connected && note("pdm.none", depth + 1)}
          </ul>
        )}
        {open && server.manager === "vcenter" && (
          <ul role="group">
            {found.length > 0 ? found : server.connected && vmRows(server, [], known, depth + 1)}
          </ul>
        )}
        {open && !leads && <ul role="group">{vmRows(server, vms, known, depth + 1)}</ul>}
      </li>
    );
  };

  return (
    <ul className="tree" role="tree" aria-label={t("pve.servers")}>
      {shown.map((server) => serverRow(server, depth))}
    </ul>
  );
}
