import type { AppInfo } from "../api/client";

// An account of LAN sharing that only looks: known once, before anything is
// shown. The server refuses what it sends anyway; this greys it out.
let only = false;

export function setRole(role: AppInfo["role"]): void {
  only = role === "viewer";
}

export function onlyLooks(): boolean {
  return only;
}
