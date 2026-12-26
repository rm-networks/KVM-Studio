/** What the Tools menu opens, in its order. */
export const TOOLS = ["designer", "labs", "scripts", "plugins"] as const;

/** The tab of the lab designer, among those of the VMs. */
export const DESIGNER_TAB = "designer";

export type Tool = (typeof TOOLS)[number];
