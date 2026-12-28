import { type ReactNode, useMemo, useState } from "react";

import { isPeerId, type VmSummary } from "../../api/client";
import { usePeersContext } from "../peers/peersContext";
import { findRemote, isRemoteTab, isServerTab, usePve } from "../pve/pveContext";
import { type GroupVm, type Selection, SelectionContext } from "./selectionContext";

interface Props {
  localVms: VmSummary[] | null;
  /** The tab shown: its VM is the first one of a selection. */
  active: string;
  children: ReactNode;
}

export function SelectionProvider({ localVms, active, children }: Props) {
  const pve = usePve();
  const peers = usePeersContext();
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());

  const selection = useMemo<Selection>(() => {
    const find = (id: string): GroupVm | null => {
      if (isRemoteTab(id)) {
        const remote = isServerTab(id) ? null : findRemote(pve, id);
        return remote && { id, remote };
      }
      const known = isPeerId(id) ? [...(peers?.vms.values() ?? [])].flat() : localVms;
      const local = known?.find((vm) => vm.uuid === id);
      return local ? { id, local } : null;
    };
    // Those that are gone since do not count.
    const vms = [...picked].map(find).filter((vm) => vm !== null);
    const several = vms.length > 1;
    return {
      has: (id) => several && picked.has(id),
      click: (e, id) => {
        if (!e.ctrlKey && !e.metaKey) {
          setPicked(new Set());
          return false;
        }
        const next = new Set(vms.length ? vms.map((vm) => vm.id) : find(active) ? [active] : []);
        if (!next.delete(id)) next.add(id);
        setPicked(next);
        return true;
      },
      of: (id) => (several && picked.has(id) ? vms : []),
      clear: () => setPicked(new Set()),
    };
  }, [picked, pve, peers, localVms, active]);

  return <SelectionContext.Provider value={selection}>{children}</SelectionContext.Provider>;
}
