import { type DragEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ChevronDown, ChevronRight, Folder, FolderOpen } from "../../icons";
import { api, type VmSummary } from "../../api/client";
import { type MenuEntry, item, sep, sub } from "../../components/menuModel";
import { useNotifier } from "../../components/notifier";
import { PeerTree } from "../peers/PeerTree";
import { usePeersContext } from "../peers/peersContext";
import { PveTree } from "../pve/PveTree";
import { usePve } from "../pve/pveContext";
import { SERVER_TYPE } from "./drag";
import { useFolds } from "./folds";
import { FolderNameDialog } from "./FolderNameDialog";
import { RowMenu } from "./RowMenu";
import { onRowKey } from "./treeKeys";

interface Props {
  localVms: VmSummary[] | null;
  active: string;
  query: string;
  runningOnly: boolean;
  onOpen: (uuid: string, name?: string) => void;
}

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

/** The servers and the other KVM Studio, in the folders they were filed in. */
export function ServerTrees({ localVms, active, query, runningOnly, onOpen }: Props) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const pve = usePve();
  const peers = usePeersContext();
  const [folders, setFolders] = useState<Record<string, string>>({});
  const [order, setOrder] = useState<string[]>([]);
  const [dropOn, setDropOn] = useState<string | null>(null);
  // The edge of the server another one is dragged over.
  const [edge, setEdge] = useState<{ id: string; where: "before" | "after" } | null>(null);
  // The servers a name is asked for: a new folder, or one that is renamed.
  const [naming, setNaming] = useState<{ servers: string[]; from: string } | null>(null);
  const enabled = pve !== null || peers !== null;
  const folds = useFolds(enabled);
  useEffect(() => {
    if (!enabled) return;
    api.serverFolders().then(setFolders, () => undefined);
    api.serverOrder().then(setOrder, () => undefined);
  }, [enabled]);
  if (!enabled) return null;

  const rank = (id: string) => (order.includes(id) ? order.indexOf(id) : order.length);
  // The servers of a manager stay under it.
  const own = (pve?.servers ?? []).filter((server) => !server.through);
  const ids = [...own, ...(peers?.peers ?? [])]
    .map((server) => server.id)
    .sort((a, b) => rank(a) - rank(b));
  const names = [...new Set(ids.flatMap((id) => folders[id] ?? []))].sort(collator.compare);
  const inFolder = (name: string) => ids.filter((id) => (folders[id] ?? "") === name);
  const file = (servers: string[], folder: string) =>
    api.fileServers(servers, folder).then(setFolders);
  const move = (servers: string[], folder: string) =>
    void file(servers, folder).catch((err: unknown) => notifyError(t("serverFolders.move"), err));

  const menu = (id: string): MenuEntry[] => [
    sep,
    sub(t("serverFolders.move"), [
      ...names.map((name) =>
        item(name, undefined, folders[id] === name ? undefined : () => move([id], name)),
      ),
      ...(names.length ? [sep] : []),
      item(t("library.newFolder"), undefined, () => setNaming({ servers: [id], from: "" })),
      item(t("serverFolders.out"), undefined, folders[id] ? () => move([id], "") : undefined),
    ]),
  ];
  // Dropped on the upper or the lower half of a server, another goes before or after it,
  // in the same folder.
  const whereOver = (e: DragEvent): "before" | "after" => {
    const box = e.currentTarget.getBoundingClientRect();
    return e.clientY < box.top + box.height / 2 ? "before" : "after";
  };
  const place = async (dragged: string, id: string, where: "before" | "after") => {
    const folder = folders[id] ?? "";
    const next = ids.filter((other) => other !== dragged);
    next.splice(next.indexOf(id) + (where === "after" ? 1 : 0), 0, dragged);
    if ((folders[dragged] ?? "") !== folder) await file([dragged], folder);
    await api.orderServers(next);
    setOrder(next);
  };
  const edgeProps = (id: string) => ({
    className: edge?.id === id ? `server-place drop-${edge.where}` : "server-place",
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(SERVER_TYPE)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      const where = whereOver(e);
      if (edge?.id !== id || edge.where !== where) setEdge({ id, where });
    },
    onDragLeave: (e: DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setEdge(null);
    },
    onDrop: (e: DragEvent) => {
      const dragged = e.dataTransfer.getData(SERVER_TYPE);
      setEdge(null);
      if (!ids.includes(dragged)) return;
      e.preventDefault();
      if (dragged === id) return;
      place(dragged, id, whereOver(e)).catch((err: unknown) =>
        notifyError(t("serverFolders.move"), err),
      );
    },
  });
  const trees = (name: string) =>
    inFolder(name).map((id) => {
      const props = {
        localVms,
        active,
        query,
        runningOnly,
        menu,
        folds,
        only: new Set([id]),
        depth: name ? 1 : 0,
      };
      return (
        <div key={id} {...edgeProps(id)}>
          <PveTree {...props} />
          <PeerTree {...props} onOpen={onOpen} />
        </div>
      );
    });
  const dropProps = (name: string) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(SERVER_TYPE)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      setDropOn(name);
    },
    onDragLeave: () => setDropOn((n) => (n === name ? null : n)),
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setDropOn(null);
      const id = e.dataTransfer.getData(SERVER_TYPE);
      if (ids.includes(id) && folders[id] !== name) move([id], name);
    },
  });

  return (
    <>
      {names.map((name) => {
        const open = query.trim() !== "" || !folds.isClosed(`folder/${name}`);
        const toggle = () => folds.toggle(`folder/${name}`);
        return (
          <div key={name}>
            <RowMenu
              entries={[
                item(t("menu.rename"), undefined, () =>
                  setNaming({ servers: inFolder(name), from: name }),
                ),
                item(t("serverFolders.empty"), undefined, () => move(inFolder(name), "")),
              ]}
            >
              <div
                className={dropOn === name ? "tree-row drop-target" : "tree-row"}
                role="button"
                aria-expanded={open}
                tabIndex={0}
                style={{ paddingLeft: 4 }}
                onClick={toggle}
                onKeyDown={(e) => onRowKey(e, toggle)}
                {...dropProps(name)}
              >
                <span className="tree-twisty">{open ? <ChevronDown /> : <ChevronRight />}</span>
                {open ? <FolderOpen className="tree-icon" /> : <Folder className="tree-icon" />}
                <span className="tree-label">{name}</span>
              </div>
            </RowMenu>
            {open && trees(name)}
          </div>
        );
      })}
      {trees("")}
      {naming && (
        <FolderNameDialog
          title={t(naming.from ? "library.renameFolderTitle" : "library.newFolderTitle")}
          initial={naming.from}
          confirmLabel={t(naming.from ? "menu.rename" : "library.create")}
          onSubmit={(name) => file(naming.servers, name).then(() => setNaming(null))}
          onClose={() => setNaming(null)}
        />
      )}
    </>
  );
}
