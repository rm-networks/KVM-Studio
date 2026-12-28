export const DEFAULT_PORT = 8006;
export const PDM_PORT = 8443;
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

/** The realms every Proxmox VE has: the accounts of its Linux, and its own. */
export const REALMS = ["pam", "pve"] as const;

/** "name@realm" in its two parts; anything else (another realm, a token) stays whole. */
export function splitUser(full: string): { user: string; realm: string } {
  const found = /^([^@!]+)@(pam|pve)$/.exec(full);
  return found
    ? { user: found[1] as string, realm: found[2] as string }
    : { user: full, realm: REALMS[0] };
}

/** The realm typed with the name ("me@company"), which then counts instead of the list. */
export const typedRealm = (user: string) => /@([^!]*)/.exec(user)?.[1] ?? null;

/** What Proxmox VE calls the account; the name of a token comes after its realm. */
export function fullUser(user: string, realm: string): string {
  const name = user.trim();
  if (typedRealm(name) !== null) return name;
  const [account, ...token] = name.split("!");
  return [`${account}@${realm}`, ...token].join("!");
}
