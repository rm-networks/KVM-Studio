import type { LabFile, SharedLab } from "../../api/client";

/** The texts of a lab in the language of the interface, when it has them. */
export function textsOf(lab: LabFile | SharedLab, language: string) {
  const own = language.startsWith("fr") ? lab.fr : null;
  const full = "description" in lab ? (lab.description ?? "") : "";
  return {
    title: own?.title || lab.title,
    summary: own?.summary || (lab.summary ?? ""),
    description: own?.description || full,
  };
}
