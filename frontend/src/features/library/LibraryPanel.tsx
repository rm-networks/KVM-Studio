import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { Check, Filter, Refresh, Search, X } from "../../icons";
import { type ApiError, isPeerId, type LibraryInfo, type VmSummary } from "../../api/client";
import { ErrorMessage } from "../../components/ErrorMessage";
import { item } from "../../components/menuModel";
import type { VmFilter, VmSort } from "./filter";
import { isRemoteTab, usePve } from "../pve/pveContext";
import { useLibraryActions } from "./libraryActionsContext";
import { LibraryTree } from "./LibraryTree";
import { RowMenu } from "./RowMenu";
import { SelectionProvider } from "./SelectionProvider";
import { ServerTrees } from "./ServerTrees";
import { buildTree } from "./tree";
import "./LibraryPanel.css";

interface Props {
  vms: VmSummary[] | null;
  library: LibraryInfo | null;
  loading: boolean;
  error: ApiError | null;
  selected: string | null;
  activeTab: string;
  onSelect: (id: string) => void;
  onOpen: (uuid: string, name?: string) => void;
  onRefresh: () => void;
  /** Opens the check of this computer; absent for a guest. */
  onRepair?: () => void;
  onClose: () => void;
}

/** Errors that come from the setup of this computer. */
const REPAIRABLE = new Set(["libvirt.unreachable", "libvirt.no_access", "libvirt.auth_failed"]);

function RadioItem({ value, label }: { value: string; label: string }) {
  return (
    <DropdownMenu.RadioItem className="menu-item" value={value}>
      <span className="menu-indicator">
        <DropdownMenu.ItemIndicator>
          <Check />
        </DropdownMenu.ItemIndicator>
      </span>
      <span className="menu-label">{label}</span>
    </DropdownMenu.RadioItem>
  );
}

export function LibraryPanel({
  vms,
  library,
  loading,
  error,
  selected,
  activeTab,
  onSelect,
  onOpen,
  onRefresh,
  onRepair,
  onClose,
}: Props) {
  const { t } = useTranslation();
  const actions = useLibraryActions();
  const pve = usePve();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<VmFilter>("all");
  const [sort, setSort] = useState<VmSort>("name");
  const narrowed = query.trim() !== "" || filter !== "all";
  const tree = useMemo(
    () =>
      vms ? buildTree(library?.folders ?? [], vms, query, filter, sort, library?.order) : null,
    [vms, library, query, filter, sort],
  );
  const vmsByUuid = useMemo(() => new Map((vms ?? []).map((vm) => [vm.uuid, vm])), [vms]);

  // Of the empty part: a VM made from here goes to My Computer.
  const menu = [
    item(t("menu.newVm"), undefined, () => actions.newVm("")),
    ...(pve ? [item(t("menu.connect"), undefined, () => pve.connect())] : []),
  ];

  return (
    <aside className="library" aria-label={t("library.title")}>
      <div className="library-header">
        <span className="library-title">{t("library.title")}</span>
        <button
          type="button"
          className="library-button"
          title={t("library.refresh")}
          aria-label={t("library.refresh")}
          onClick={onRefresh}
          disabled={loading}
        >
          <Refresh className={loading ? "spin" : undefined} />
        </button>
        <button
          type="button"
          className="library-button"
          title={t("library.close")}
          aria-label={t("library.close")}
          onClick={onClose}
        >
          <X />
        </button>
      </div>
      <div className="library-search">
        <Search className="library-search-icon" aria-hidden />
        <input
          type="search"
          value={query}
          placeholder={t("library.search")}
          aria-label={t("library.search")}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") setQuery("");
          }}
        />
        <DropdownMenu.Root>
          <DropdownMenu.Trigger
            className={filter !== "all" ? "library-button active" : "library-button"}
            title={t("library.filter")}
            aria-label={t("library.filter")}
          >
            <Filter />
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content className="menu" align="end" sideOffset={2}>
              <DropdownMenu.Label className="menu-group-label">
                {t("library.show")}
              </DropdownMenu.Label>
              <DropdownMenu.RadioGroup
                value={filter}
                onValueChange={(v) => setFilter(v as VmFilter)}
              >
                <RadioItem value="all" label={t("library.allVms")} />
                <RadioItem value="running" label={t("library.runningVms")} />
              </DropdownMenu.RadioGroup>
              <DropdownMenu.Separator className="menu-separator" />
              <DropdownMenu.Label className="menu-group-label">
                {t("library.sortBy")}
              </DropdownMenu.Label>
              <DropdownMenu.RadioGroup value={sort} onValueChange={(v) => setSort(v as VmSort)}>
                <RadioItem value="name" label={t("library.sortName")} />
                <RadioItem value="state" label={t("library.sortState")} />
              </DropdownMenu.RadioGroup>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
      </div>
      <RowMenu entries={menu}>
        <div
          className="library-content"
          onContextMenu={(e) => {
            // A row has its own menu, or none.
            if (e.target instanceof Element && e.target.closest(".tree-row")) e.preventDefault();
          }}
        >
          {error && (
            <ErrorMessage
              error={error}
              onRetry={onRefresh}
              onRepair={REPAIRABLE.has(error.code) ? onRepair : undefined}
            />
          )}
          {!error && tree === null && <p className="library-note">{t("library.loading")}</p>}
          <SelectionProvider localVms={vms} active={activeTab}>
            {tree !== null && (
              <LibraryTree
                root={tree}
                selected={selected}
                inactive={isRemoteTab(activeTab) || isPeerId(activeTab)}
                onSelect={onSelect}
                onOpen={onOpen}
                forceOpen={narrowed}
                emptyLabel={narrowed ? t("library.noMatch") : undefined}
                vmsByUuid={vmsByUuid}
              />
            )}
            <ServerTrees
              localVms={vms}
              active={activeTab}
              query={query}
              runningOnly={filter === "running"}
              onOpen={onOpen}
            />
          </SelectionProvider>
        </div>
      </RowMenu>
    </aside>
  );
}
