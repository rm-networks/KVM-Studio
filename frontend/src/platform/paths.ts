/** Paths of the computer running KVM Studio: /srv/iso, or D:\\ISO on Windows. */

export function isAbsolutePath(path: string): boolean {
  return /^(\/|[A-Za-z]:[\\/]|\\\\)/.test(path);
}

export function baseName(path: string): string {
  // On Linux a backslash is an ordinary character of a name.
  const cut = path.startsWith("/") ? path.lastIndexOf("/") : path.search(/[\\/][^\\/]*$/);
  return path.slice(cut + 1);
}

/** The folder a file is in; the top one keeps its separator: "/", "D:\\". */
export function folderOf(path: string): string {
  const folder = path.slice(0, path.length - baseName(path).length).replace(/[\\/]$/, "");
  return /^([A-Za-z]:)?$/.test(folder) ? folder + (folder ? "\\" : "/") : folder;
}

/** A file in a folder, written as the folder is. */
export function inFolder(folder: string, ...names: string[]): string {
  const separator = folder.includes("\\") ? "\\" : "/";
  return [folder.replace(/[\\/]$/, ""), ...names].join(separator);
}
