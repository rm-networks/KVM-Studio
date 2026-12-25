/** The windows of the Tools menu, in its order. */
export const TOOLS = ["scripts", "plugins"] as const;

export type Tool = (typeof TOOLS)[number];
