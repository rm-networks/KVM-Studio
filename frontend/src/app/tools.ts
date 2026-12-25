/** The windows of the Tools menu, in its order. */
export const TOOLS = ["designer", "labs", "scripts", "plugins"] as const;

export type Tool = (typeof TOOLS)[number];
