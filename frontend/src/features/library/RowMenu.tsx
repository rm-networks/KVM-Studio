import * as ContextMenu from "@radix-ui/react-context-menu";
import type { ReactNode } from "react";

import { MenuEntries } from "../../components/MenuEntries";
import type { MenuEntry } from "../../components/menuModel";

/** The menu of a row that is not a VM of this computer. */
export function RowMenu({ entries, children }: { entries: MenuEntry[]; children: ReactNode }) {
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
