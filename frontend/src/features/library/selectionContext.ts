import { createContext, type MouseEvent, useContext } from "react";

import type { CopySource } from "../pve/pveContext";

/** Several VMs picked with Ctrl+click, of this computer and of the servers. */
export interface Selection {
  /** Whether this VM is one of several. */
  has: (id: string) => boolean;
  /** To be called first by a click on a VM: true when it only changed the selection. */
  click: (e: MouseEvent, id: string) => boolean;
  /** The VMs a menu opened on this one is about: itself, or all those selected. */
  of: (id: string) => GroupVm[];
  clear: () => void;
}

export type GroupVm = CopySource & { id: string };

export const SelectionContext = createContext<Selection>({
  has: () => false,
  click: () => false,
  of: () => [],
  clear: () => undefined,
});

/** Inside the menu of a selection: the one of the row stays closed. */
export const InGroup = createContext(false);

export const useSelection = () => useContext(SelectionContext);
