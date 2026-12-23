interface Node {
  name: string;
  parent: string | null;
}

export interface Row<S extends Node> {
  snap: S;
  depth: number;
}

/** Snapshots in tree order: each one followed by its children, oldest first. */
export function treeRows<S extends Node>(snaps: S[]): Row<S>[] {
  const rows: Row<S>[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const snap of snaps.filter((s) => s.parent === parent)) {
      rows.push({ snap, depth });
      walk(snap.name, depth + 1);
    }
  };
  walk(null, 0);
  return rows;
}
