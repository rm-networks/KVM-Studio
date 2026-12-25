import { api, ApiError, type LabPlan } from "../../api/client";

const MAX_FILE = 1024 * 1024;

/** A lab file, read and checked by the backend. */
export async function readLab(file: File): Promise<LabPlan> {
  const bad = (detail: string) => new ApiError(422, "lab.bad_file", detail);
  if (file.size > MAX_FILE) throw bad("the file is too long");
  let lab: unknown;
  try {
    lab = JSON.parse(await file.text());
  } catch {
    throw bad("this is not JSON");
  }
  if (typeof lab !== "object" || lab === null || Array.isArray(lab)) throw bad("no lab in it");
  return api.planLab(lab);
}
