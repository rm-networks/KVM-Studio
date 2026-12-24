/**
 * Gives the title bar of the window the colour of the page (Windows).
 * Returns what stops following the theme of the system.
 */
export function followTheme(theme: "system" | "light" | "dark"): () => void {
  const system = window.matchMedia?.("(prefers-color-scheme: dark)");
  const tell = () => {
    const dark = theme === "dark" || (theme === "system" && system?.matches === true);
    void window.pywebview?.api?.set_dark?.(dark);
  };
  tell();
  // The functions of the window may come after the page.
  window.addEventListener("pywebviewready", tell);
  system?.addEventListener?.("change", tell);
  return () => {
    window.removeEventListener("pywebviewready", tell);
    system?.removeEventListener?.("change", tell);
  };
}
