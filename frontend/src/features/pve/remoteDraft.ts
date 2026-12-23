import type { PveHardware, PveOptionsChange } from "../../api/client";

type Draft = Required<Omit<PveOptionsChange, "digest" | "tags">> & { tags: string };

export const draftOf = (hw: PveHardware, name: string) => ({
  name,
  memory_mib: hw.memory_mib,
  sockets: hw.sockets,
  cores: hw.cores,
  cpu: hw.cpu,
  display: hw.display,
  agent: hw.agent,
  autostart: hw.autostart,
  protection: hw.protection,
  notes: hw.notes,
  tags: hw.tags.join(" "),
  boot: hw.boot,
});
export type Values = ReturnType<typeof draftOf>;

/** What changed only: the rest of the VM is left alone. */
export function changeOf(before: Values, after: Values): Partial<PveOptionsChange> {
  const change = Object.fromEntries(
    Object.entries(after).filter(
      ([key, value]) => JSON.stringify(value) !== JSON.stringify(before[key as keyof Values]),
    ),
  ) as Partial<Draft>;
  const { tags, ...rest } = change;
  return tags === undefined
    ? rest
    : {
        ...rest,
        tags: tags
          .toLowerCase()
          .split(/[\s,;]+/)
          .filter(Boolean),
      };
}
