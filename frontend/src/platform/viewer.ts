import type { AppInfo } from "../api/client";

// What an account of LAN sharing may do: known once, before anything is
// shown. The server refuses the rest anyway; this greys it out.
let looks = false;
let some = false;

export function setRole(role: AppInfo["role"], limited = false): void {
  looks = role === "viewer";
  some = limited;
}

/** It only looks. */
export function onlyLooks(): boolean {
  return looks;
}

/** It uses the VMs it was given: it makes, copies, moves and deletes none. */
export function onlySomeVms(): boolean {
  return some;
}
