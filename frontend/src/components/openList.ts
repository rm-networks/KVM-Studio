/**
 * Escape closes the drop-down list that is open, and not the window around it
 * as well. The windows listen on the document: this is asked before them.
 */
export function keepEscapeForLists(): () => void {
  const listen = (e: KeyboardEvent) => {
    if (e.key === "Escape" && CSS.supports("selector(:open)")) {
      if (document.querySelector("select:open")) e.stopPropagation();
    }
  };
  window.addEventListener("keydown", listen, true);
  return () => window.removeEventListener("keydown", listen, true);
}
