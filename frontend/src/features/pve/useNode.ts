import { useEffect, useState } from "react";

import { ApiError, api, type PveNode } from "../../api/client";

export const asError = (err: unknown) =>
  err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));

export interface NodeChoice {
  nodes: string[];
  node: string;
  setNode: (node: string) => void;
  resources: PveNode | null;
  error: ApiError | null;
}

/** The nodes of a server, the chosen one, and what it offers to a new VM. */
export function useNode(server: string | undefined): NodeChoice {
  const [nodes, setNodes] = useState<{ server: string; names: string[] } | null>(null);
  const [chosen, setNode] = useState("");
  const [found, setFound] = useState<{ key: string; resources: PveNode } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const names = nodes && nodes.server === server ? nodes.names : [];
  const node = names.includes(chosen) ? chosen : (names[0] ?? "");
  const key = `${server ?? ""}/${node}`;

  useEffect(() => {
    if (!server) return;
    let gone = false;
    api.pveNodes(server).then(
      (list) => {
        if (gone) return;
        setError(null);
        setNodes({ server, names: list });
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [server]);

  useEffect(() => {
    if (!server || !node) return;
    let gone = false;
    api.pveNode(server, node).then(
      (resources) => {
        if (gone) return;
        setError(null);
        setFound({ key: `${server}/${node}`, resources });
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [server, node]);

  return {
    nodes: names,
    node,
    setNode,
    resources: found?.key === key ? found.resources : null,
    error,
  };
}

export const NIC_MODELS = ["virtio", "e1000", "e1000e", "rtl8139", "vmxnet3"] as const;
export const BUSES = ["scsi", "virtio", "sata"] as const;
export const ESXI_NICS = ["vmxnet3", "e1000e", "e1000"] as const;
export const ESXI_BUSES = ["scsi", "sata"] as const;
export const DISPLAYS = ["std", "virtio", "vmware", "cirrus"] as const;
/** The models worth a look first; the server knows many more. */
export const CPU_MODELS = ["x86-64-v2-AES", "x86-64-v3", "x86-64-v4", "host"] as const;

/** Storages of a node that take the disks of a VM, the one with the most room first. */
export function diskStorages(resources: PveNode | null): PveNode["storages"] {
  return (resources?.storages ?? [])
    .filter((s) => s.content.includes("images"))
    .sort((a, b) => b.free - a.free);
}

/** A name Proxmox VE takes: letters, digits, hyphens, and dots between them. */
export const isRemoteName = (name: string) =>
  name.length > 0 &&
  name
    .split(".")
    .every((l) => l.length <= 63 && /^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$/.test(l));

/** ESXi takes nearly anything. */
export const isEsxiName = (name: string) =>
  name.trim().length > 0 && name.length <= 80 && !/[\p{Cc}/\\%]/u.test(name);

/** The closest name it takes. */
export const asRemoteName = (name: string) =>
  name
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replace(/[^A-Za-z0-9]+/g, "-")
    .slice(0, 63)
    .replace(/^-+|-+$/g, "") || "vm";
