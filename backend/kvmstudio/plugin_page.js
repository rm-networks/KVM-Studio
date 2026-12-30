/*
 * For the pages of plugins: <script src="kvmstudio.js"></script>. See docs/PLUGINS.md.
 * The page lives apart from the interface: they only exchange messages.
 */
window.kvmstudio = (() => {
  const waiting = new Map();
  let last = 0;
  let opened;
  const ready = new Promise((done) => (opened = done));
  const tell = (message) => window.parent.postMessage({ kvmstudio: true, ...message }, "*");

  window.addEventListener("message", ({ source, data }) => {
    if (source !== window.parent || !data?.kvmstudio) return;
    if (data.kind === "ready") {
      const root = document.documentElement;
      for (const [name, value] of Object.entries(data.colors)) root.style.setProperty(name, value);
      root.style.colorScheme = data.theme;
      root.dataset.theme = data.theme;
      root.lang = data.language;
      opened({ theme: data.theme, language: data.language, vm: data.vm, server: data.server });
    }
    const asked = waiting.get(data.id);
    if (data.kind !== "answer" || !asked) return;
    waiting.delete(data.id);
    if (data.error === undefined) asked.done(data.answer);
    else asked.failed(new Error(data.error));
  });
  window.addEventListener("keydown", (e) => {
    // As in the other windows, unless the page used the key itself.
    setTimeout(() => e.key === "Escape" && !e.defaultPrevented && tell({ kind: "close" }));
  });
  tell({ kind: "hello" });

  return {
    /** Resolves once the window is there: { theme, language, vm, server }. */
    ready,
    /** What answer(data, place) of the plugin returns; rejects with what it raises. */
    call: (data = null) =>
      new Promise((done, failed) => {
        waiting.set(++last, { done, failed });
        tell({ kind: "ask", id: last, data });
      }),
    /** Closes the window. */
    close: () => tell({ kind: "close" }),
    /** Changes its title. */
    setTitle: (title) => tell({ kind: "title", title: String(title) }),
  };
})();
