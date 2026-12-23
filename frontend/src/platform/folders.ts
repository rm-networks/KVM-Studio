import type { FileKind } from "./hostClipboard";

/** Native folder picker of the desktop window; null in a browser (type the path). */
export function folderPicker(): ((start: string | null) => Promise<string | null>) | null {
  const api = window.pywebview?.api;
  if (!api?.choose_folder) return null;
  const choose = api.choose_folder;
  return (start) => choose(start);
}

/** Native picker for a file; null in a browser (the backend lists the files). */
export function filePicker(
  kind: FileKind,
): ((start: string | null) => Promise<string | null>) | null {
  const api = window.pywebview?.api;
  if (!api?.choose_file) return null;
  const choose = api.choose_file;
  return (start) => choose(kind, start);
}
