import type { Snapshot } from "../../api/client";

export const shownName = (s: Snapshot) => s.label || s.name;
