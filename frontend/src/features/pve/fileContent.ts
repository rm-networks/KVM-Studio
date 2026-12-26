export type FileContent = "iso" | "import" | "vztmpl";

const ENDS: Record<FileContent, RegExp> = {
  iso: /\.(iso|img)$/i,
  import: /\.(ova|qcow2|raw|vmdk)$/i,
  vztmpl: /\.tar\.(gz|xz|zst)$/i,
};

/** What Proxmox VE makes of a file, by its name; null for what no storage takes. */
export const contentOf = (name: string): FileContent | null =>
  (Object.keys(ENDS) as FileContent[]).find((content) => ENDS[content].test(name)) ?? null;
