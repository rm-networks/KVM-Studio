export const DEFAULT_PORT = 8006;
export const ESXI_PORT = 443;
/** LAN sharing of another KVM Studio. */
export const PEER_PORT = 60443;

export const MAX_NAME = 64;

/** What a server is called: the name the person gave it, else its address. */
export const shownName = (server: { host: string; name: string }) => server.name || server.host;

/** "host", "host:port", "[v6]:port" or a pasted https:// address. */
export function splitAddress(
  text: string,
  defaultPort = DEFAULT_PORT,
): { host: string; port: number } {
  const bare = text
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/[/?#].*$/, "");
  const match = /^(\[[^\]]*\]|[^:]*):(\d{1,5})$/.exec(bare);
  return match
    ? { host: match[1] as string, port: Number(match[2]) }
    : { host: bare, port: defaultPort };
}
