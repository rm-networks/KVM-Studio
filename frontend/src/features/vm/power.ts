import type { PowerAction, VmState, VmSummary } from "../../api/client";
import { onlyLooks } from "../../platform/viewer";

const POWER_ACTIONS: PowerAction[] = [
  "start",
  "shutdown",
  "reboot",
  "pause",
  "resume",
  "poweroff",
  "reset",
];

/** The entries of a power menu: Resume takes the place of Pause on a paused VM. */
export function powerActions(allows: (action: PowerAction) => boolean): PowerAction[] {
  const hidden = allows("resume") ? "pause" : "resume";
  return POWER_ACTIONS.filter((action) => action !== hidden);
}

/** Which power actions make sense in a given state. */
export function powerAllowed(state: VmState, action: PowerAction): boolean {
  const active = state !== "shutoff" && state !== "crashed";
  switch (action) {
    case "start":
      return !active;
    case "shutdown":
    case "reboot":
    case "pause":
      return state === "running";
    case "resume":
      return state === "paused";
    case "reset":
      return state === "running" || state === "paused";
    case "poweroff":
      return active;
  }
}

/** A VM of another host, for the toolbar and the full screen bar. */
export interface PowerTarget {
  name: string;
  allows: (action: PowerAction) => boolean;
  power: (action: PowerAction) => void;
}

/** The same for a VM: a template never starts. */
export function vmAllows(vm: VmSummary, action: PowerAction): boolean {
  return !onlyLooks() && !vm.template && powerAllowed(vm.state, action);
}
