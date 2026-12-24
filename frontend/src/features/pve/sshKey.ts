import type { ApiError } from "../../api/client";

export interface UnknownKey {
  fingerprint: string;
  /** The address that showed it. */
  host: string;
  changed: boolean;
}

/** The SSH key to accept, when that is what an attempt failed on. */
export function unknownKey(error: ApiError): UnknownKey | null {
  const changed = error.code === "pve.ssh_changed";
  if (!changed && error.code !== "pve.ssh_unknown") return null;
  const [fingerprint = "", host = ""] = error.detail.split(" ");
  return { fingerprint, host, changed };
}
