import type { ApiError } from "../../api/client";

export interface UnknownKey {
  fingerprint: string;
  changed: boolean;
}

/** The SSH key to accept, when that is what an attempt failed on. */
export const unknownKey = (error: ApiError): UnknownKey | null =>
  error.code === "pve.ssh_unknown" || error.code === "pve.ssh_changed"
    ? { fingerprint: error.detail, changed: error.code === "pve.ssh_changed" }
    : null;
