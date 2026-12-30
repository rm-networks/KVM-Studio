import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, type ApiError } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { asError } from "../pve/useNode";
import { type OpenWindow, openPluginWindow, usePluginWindow } from "./pluginStore";
import "./PluginWindow.css";

// The frame of a dialog around the page: its title bar and its borders.
const AROUND = { width: 2, height: 37 };

/** The colours of the interface, for the page to look like it. */
function colors(): Record<string, string> {
  const style = getComputedStyle(document.documentElement);
  const names = ["bg", "surface", "surface-alt", "border", "border-strong", "text", "text-muted"];
  names.push("accent", "accent-hover", "accent-text", "accent-fg", "hover", "selection", "danger");
  names.push("font-ui", "font-mono", "font-size", "radius");
  return Object.fromEntries(names.map((n) => [`--${n}`, style.getPropertyValue(`--${n}`).trim()]));
}

/** What kvmstudio.js, in the page, sends to us. */
type Message =
  | { kind: "hello" }
  | { kind: "close" }
  | { kind: "title"; title: string }
  | { kind: "ask"; id: number; data: unknown };

function Page({ window: shown, onClose }: { window: OpenWindow; onClose: () => void }) {
  const { i18n } = useTranslation();
  const [path, setPath] = useState<string | null>(null);
  const [title, setTitle] = useState(shown.name);
  const [error, setError] = useState<ApiError | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const { plugin, number, place, vm, server } = shown;

  useEffect(() => {
    let gone = false;
    api.openPluginWindow(plugin, number, place).then(
      (page) => !gone && setPath(page.path),
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [plugin, number, place]);

  useEffect(() => {
    const listen = ({ source, data }: MessageEvent) => {
      const page = frame.current?.contentWindow;
      if (!page || source !== page || !(data as { kvmstudio?: true } | null)?.kvmstudio) return;
      // Its origin is its own, which no address names: "*" only reaches this very page.
      const tell = (message: object) => page.postMessage({ kvmstudio: true, ...message }, "*");
      const message = data as Message;
      if (message.kind === "close") onClose();
      else if (message.kind === "title") setTitle(String(message.title).slice(0, 200));
      else if (message.kind === "hello") {
        const theme = getComputedStyle(document.documentElement).colorScheme;
        tell({ kind: "ready", colors: colors(), theme, language: i18n.language, vm, server });
      } else {
        const { id } = message;
        api.askPlugin(plugin, number, place, message.data).then(
          ({ answer }) => tell({ kind: "answer", id, answer }),
          (err: unknown) => {
            const { detail, code } = asError(err);
            tell({ kind: "answer", id, error: detail || code });
          },
        );
      }
    };
    window.addEventListener("message", listen);
    return () => window.removeEventListener("message", listen);
  }, [i18n, onClose, plugin, number, place, vm, server]);

  return (
    <Dialog
      open
      width={shown.width + AROUND.width}
      height={shown.height + AROUND.height}
      title={title}
      onOpenChange={(open) => !open && onClose()}
    >
      {error && <ErrorMessage error={error} />}
      {path && (
        <iframe
          ref={frame}
          className="plugin-page"
          title={shown.name}
          src={path}
          // The same as its headers say (security_headers.py).
          sandbox="allow-scripts allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads"
          onLoad={() => frame.current?.focus()}
        />
      )}
    </Dialog>
  );
}

const close = () => openPluginWindow(null);

/** The window of a plugin that is open: a page its author made. */
export function PluginWindow() {
  const shown = usePluginWindow();
  return shown && <Page window={shown} onClose={close} />;
}
