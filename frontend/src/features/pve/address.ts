export const DEFAULT_PORT = 8006;

/** "host", "host:port", "[v6]:port" or a pasted https:// address. */
export function splitAddress(text: string): { host: string; port: number } {
  const bare = text
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/[/?#].*$/, "");
  const match = /^(\[[^\]]*\]|[^:]*):(\d{1,5})$/.exec(bare);
  return match
    ? { host: match[1] as string, port: Number(match[2]) }
    : { host: bare, port: DEFAULT_PORT };
}
