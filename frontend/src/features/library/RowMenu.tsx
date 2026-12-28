import * as ContextMenu from "@radix-ui/react-context-menu";
import { type ReactNode, useContext } from "react";

import { MenuEntries } from "../../components/MenuEntries";
import type { MenuEntry } from "../../components/menuModel";
import { InGroup } from "./selectionContext";

/** The menu of a row that is not a VM of this computer. */
export function RowMenu({ entries, children }: { entries: MenuEntry[]; children: ReactNode }) {
  const inGroup = useContext(InGroup);
  return (
    <ContextMenu.Root>
      <ContextMenu.Trigger asChild disabled={inGroup}>
        {children}
      </ContextMenu.Trigger>
      <ContextMenu.Portal>
        <ContextMenu.Content className="menu">
          <MenuEntries entries={entries} kind="context" />
        </ContextMenu.Content>
      </ContextMenu.Portal>
    </ContextMenu.Root>
  );
}
