import type { PowerAction, VmState, VmSummary } from "../../api/client";

export const POWER_ACTIONS: PowerAction[] = ["start", "shutdown", "reboot", "poweroff", "reset"];

/** Which power actions make sense in a given state. */
export function powerAllowed(state: VmState, action: PowerAction): boolean {
  const active = state !== "shutoff" && state !== "crashed";
  switch (action) {
    case "start":
      return !active;
    case "shutdown":
    case "reboot":
      return state === "running";
    case "reset":
      return state === "running" || state === "paused";
    case "poweroff":
      return active;
  }
}

/** The same for a VM: a template never starts. */
export function vmAllows(vm: VmSummary, action: PowerAction): boolean {
  return !vm.template && powerAllowed(vm.state, action);
}
