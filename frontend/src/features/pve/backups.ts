/** What happens to a VM that runs while it is backed up. */
export const MODES = ["snapshot", "suspend", "stop"] as const;
export type BackupMode = (typeof MODES)[number];
