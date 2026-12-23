import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../../api/client";
import { getToken } from "../../api/token";
import { socketUrl } from "./socketUrl";
import "./SerialConsole.css";

type Status = "connecting" | "connected" | "closed";

interface Props {
  /** The address of the WebSocket; asked again at each connection. */
  source: () => string | Promise<string>;
  /** The other end wants to know the size of the terminal. */
  sized?: boolean;
}

/** A terminal (xterm.js) over a WebSocket: serial console of a VM (F-63), shell of a server. */
export function TerminalView({ source, sized = false }: Props) {
  const { t } = useTranslation();
  const boxRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<Status>("connecting");
  const [reason, setReason] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const term = new Terminal({
      convertEol: false,
      cursorBlink: true,
      fontFamily: "monospace",
      fontSize: 14,
      scrollback: 5000,
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(box);
    fit.fit();
    const encoder = new TextEncoder();
    let socket: WebSocket | null = null;
    let gone = false;
    const send = (data: string | Uint8Array<ArrayBuffer>) => {
      if (socket?.readyState === WebSocket.OPEN) socket.send(data);
    };
    const tellSize = () => {
      if (sized) send(JSON.stringify({ cols: term.cols, rows: term.rows }));
    };
    const resize = new ResizeObserver(() => {
      if (box.offsetWidth === 0) return; // behind another tab
      fit.fit();
      tellSize();
    });
    resize.observe(box);
    const connect = async () => {
      const url = await source();
      if (gone) return;
      socket = new WebSocket(url, ["binary", `kvmstudio.${getToken() ?? ""}`]);
      socket.binaryType = "arraybuffer";
      socket.onopen = () => {
        setStatus("connected");
        tellSize();
        term.focus();
      };
      socket.onmessage = (e: MessageEvent<ArrayBuffer>) => term.write(new Uint8Array(e.data));
      socket.onclose = (e) => {
        setStatus("closed");
        setReason(e.code >= 4000 ? e.reason : "");
      };
    };
    connect().catch((err: unknown) => {
      if (gone) return;
      setStatus("closed");
      setReason(err instanceof ApiError ? err.code : "");
    });
    const typed = term.onData((data) => send(encoder.encode(data)));
    return () => {
      gone = true;
      typed.dispose();
      resize.disconnect();
      socket?.close();
      term.dispose();
    };
  }, [source, sized, attempt]);

  return (
    <div className="serial-console">
      <div className="serial-screen" ref={boxRef} />
      {status !== "connected" && (
        <div className="serial-overlay">
          {status === "connecting" ? (
            <span>{t("serial.connecting")}</span>
          ) : (
            <>
              <span>
                {reason
                  ? t(`errors.${reason}`, { defaultValue: t("serial.closed") })
                  : t("serial.closed")}
              </span>
              <button
                type="button"
                className="button"
                onClick={() => {
                  setStatus("connecting");
                  setAttempt((n) => n + 1);
                }}
              >
                {t("console.reconnect")}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** Serial console of a VM of this computer. */
export function SerialConsole({ uuid }: { uuid: string }) {
  const source = useCallback(
    () => socketUrl(`/api/vms/${encodeURIComponent(uuid)}/serial`),
    [uuid],
  );
  return <TerminalView source={source} />;
}
