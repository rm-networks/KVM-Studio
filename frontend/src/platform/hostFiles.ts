import { type DragEvent, useEffect, useRef } from "react";

/** Files of the file manager, not a row dragged inside the window. */
export const carriesFiles = (e: { dataTransfer: DataTransfer | null }) =>
  e.dataTransfer?.types.includes("Files") ?? false;

/** Paths on this computer of the files just dropped; null in a browser, which hides them. */
export async function droppedFiles(): Promise<string[] | null> {
  return (await window.pywebview?.api?.dropped_files?.()) ?? null;
}

/** Those copied in the file manager; null in a browser. */
export async function copiedFiles(): Promise<string[] | null> {
  return (await window.pywebview?.api?.clipboard_files?.()) ?? null;
}

/** For what takes files; onOver tells when they are above it. */
export function takesFiles(
  onFiles: (paths: string[] | null) => void,
  onOver?: (over: boolean) => void,
) {
  return {
    onDragOver: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = "copy";
      onOver?.(true);
    },
    onDragLeave: () => onOver?.(false),
    onDrop: (e: DragEvent) => {
      if (!carriesFiles(e)) return;
      e.preventDefault();
      e.stopPropagation();
      onOver?.(false);
      void droppedFiles().then(onFiles);
    },
  };
}

const TYPING = "input, textarea, select, [contenteditable=true]";

/** Ctrl+V with files in the clipboard, unless a field or a dialog has the keyboard. */
export function usePastedFiles(
  active: boolean,
  onFiles: (paths: string[]) => void,
  inDialog = false,
) {
  const latest = useRef(onFiles);
  useEffect(() => {
    latest.current = onFiles;
  });
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "v" || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey)
        return;
      if (e.target instanceof Element && e.target.closest(TYPING)) return;
      if (!inDialog && document.querySelector("[role=dialog]")) return;
      void copiedFiles().then((paths) => paths?.length && latest.current(paths));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, inDialog]);
}

/** A file dropped beside what takes it must not replace the page. */
export function refuseOtherFiles(): () => void {
  const refuse = (e: globalThis.DragEvent) => {
    if (e.defaultPrevented || !carriesFiles(e)) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "none";
  };
  window.addEventListener("dragover", refuse);
  window.addEventListener("drop", refuse);
  return () => {
    window.removeEventListener("dragover", refuse);
    window.removeEventListener("drop", refuse);
  };
}
