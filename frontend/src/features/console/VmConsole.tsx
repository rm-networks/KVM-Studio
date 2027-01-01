import { Users } from "../../icons";
import { onlyLooks } from "../../platform/viewer";
import RFB from "@novnc/novnc";
import {
  type Dispatch,
  type ReactNode,
  type SetStateAction,
  useEffect,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import { api, type DisplayInfo, vmPath } from "../../api/client";
import { getToken } from "../../api/token";
import { LoadingCubes } from "../../components/LoadingCubes";
import { useNotifier } from "../../components/notifier";
import { hostClipboard } from "../../platform/hostClipboard";
import { takesFiles } from "../../platform/hostFiles";
import { ConfirmDialog } from "../vm/ConfirmDialog";
import { HideNotice } from "./HideNotice";
import { useClipboardNotice } from "./clipboardNotice";
import { useBootSplash } from "./bootSplash";
import { ClipboardBridge } from "./clipboardBridge";
import {
  getAutofit,
  registerConsole,
  subscribeAutofit,
  unregisterConsole,
  updateConsole,
} from "./consoleRegistry";
import { followMouse } from "./consoleMouse";
import { pressCombo } from "./keys";
import { followLocks, type Locks } from "./guestLocks";
import { socketUrl } from "./socketUrl";
import { isShared, subscribeViewers, useViewers } from "./viewers";
import { quickEcho } from "./quickEcho";
import { repairAfterMovement } from "./wholePicture";
import "./VmConsole.css";

type Status = "connecting" | "connected" | "disconnected" | "timeout";

// A console out of sight that long (another tab, window minimized) lets go
// of its VNC stream: decoding and drawing it costs CPU for nothing. It
// connects again as soon as it shows.
const PAUSE_HIDDEN_MS = 15_000;

/** True once the element has been out of sight for PAUSE_HIDDEN_MS. */
function useHiddenFor(ref: { current: HTMLElement | null }, ms: number): boolean {
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    let inView = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const update = () => {
      clearTimeout(timer);
      if (inView && document.visibilityState !== "hidden") setHidden(false);
      else timer = setTimeout(() => setHidden(true), ms);
    };
    const observer = new IntersectionObserver((entries) => {
      inView = entries.some((e) => e.isIntersecting);
      update();
    });
    observer.observe(el);
    document.addEventListener("visibilitychange", update);
    return () => {
      clearTimeout(timer);
      observer.disconnect();
      document.removeEventListener("visibilitychange", update);
    };
  }, [ref, ms]);
  return hidden;
}

// A console that has not answered by then will not: say so instead of waiting.
const CONNECT_TIMEOUT_MS = 15_000;
// Autofit Guest: the size is asked once the console has stopped changing for
// this long, so dragging a window edge does not make the guest change mode at
// every step. A guest with a virtio display and a Wayland session follows.
export const AUTOFIT_DELAY_MS = 400;

// X11 keysyms replayed after a paste shortcut.
const XK_V = 0x0076;
const XK_INSERT = 0xff63;
// Lets the guest agent take the clipboard before the paste keystroke arrives.
const PASTE_DELAY_MS = 150;

const consoleUrl = (uuid: string) => socketUrl(`${vmPath(uuid)}/console`);

function pasteKey(e: KeyboardEvent): [number, string] | null {
  if (e.ctrlKey && !e.altKey && !e.metaKey && e.code === "KeyV") return [XK_V, "KeyV"];
  if (e.shiftKey && !e.ctrlKey && e.code === "Insert") return [XK_INSERT, "Insert"];
  return null;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function VmConsole({
  uuid,
  onFiles,
}: {
  uuid: string;
  onFiles?: (paths: string[] | null) => void;
}) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [display, setDisplay] = useState<DisplayInfo | null>(null);
  const [check, setCheck] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [connected, setConnected] = useState(false);
  const splash = useBootSplash(uuid, connected);

  useEffect(() => {
    let cancelled = false;
    api
      .display(uuid)
      .then((info) => !cancelled && setDisplay(info))
      .catch((err: unknown) => !cancelled && notifyError(t("console.title"), err));
    return () => {
      cancelled = true;
    };
  }, [uuid, check, notifyError, t]);

  if (display === null) {
    return (
      <div className="console">
        {splash ? (
          <BootSplash />
        ) : (
          <div className="console-overlay console-loading">
            <LoadingCubes message={t("console.connecting")} />
          </div>
        )}
      </div>
    );
  }
  if (display.live.includes("vnc")) {
    return (
      <VncScreen uuid={uuid} splash={splash} onConnected={setConnected} onFiles={onFiles}>
        {!display.clipboard && !display.clipboard_isolated && (
          <ClipboardNotice
            uuid={uuid}
            pending={display.clipboard_config}
            onChanged={() => setCheck((n) => n + 1)}
          />
        )}
      </VncScreen>
    );
  }

  // A SPICE display (virt-manager): turning copy and paste on also gives the
  // console the display it uses, so it is the only thing to offer.
  const spice = display.live.includes("spice") || display.config.includes("spice");
  if (spice) {
    return (
      <div className="console">
        <ClipboardNotice
          uuid={uuid}
          centered
          pending={display.config.includes("vnc") && display.clipboard_config}
          onChanged={() => setCheck((n) => n + 1)}
        />
      </div>
    );
  }

  const vncConfigured = display.config.includes("vnc");
  return (
    <div className="console">
      <div className="console-overlay console-notice">
        {vncConfigured ? (
          <span>{t("console.restartForVnc")}</span>
        ) : (
          <>
            <span>{t("console.noDisplay")}</span>
            <button type="button" className="button" onClick={() => setConfirming(true)}>
              {t("console.addVnc")}
            </button>
          </>
        )}
      </div>
      {confirming && (
        <ConfirmDialog
          title={t("console.addVnc")}
          message={t("console.addVncConfirm")}
          confirmLabel={t("console.addVnc")}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            api
              .addVnc(uuid)
              .then(() => setCheck((n) => n + 1))
              .catch((err: unknown) => notifyError(t("console.addVnc"), err));
          }}
        />
      )}
    </div>
  );
}

/** Copy and paste is off: the agent port belongs to SPICE, or there is no agent channel. */
function ClipboardNotice({
  uuid,
  pending,
  centered = false,
  onChanged,
}: {
  uuid: string;
  pending: boolean;
  /** Alone on the console (no screen yet) rather than over the screen. */
  centered?: boolean;
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [confirming, setConfirming] = useState(false);
  const [shown, hide] = useClipboardNotice(uuid);
  if (!centered && !shown) return null;
  return (
    <div className={centered ? "console-overlay console-notice" : "console-banner"}>
      <span>{pending ? t("console.restartForClipboard") : t("console.clipboardOff")}</span>
      {!pending && (
        <button type="button" className="button" onClick={() => setConfirming(true)}>
          {t("console.enableClipboard")}
        </button>
      )}
      {!centered && <HideNotice onHide={hide} />}
      {confirming && (
        <ConfirmDialog
          title={t("console.enableClipboard")}
          message={t("console.enableClipboardConfirm")}
          confirmLabel={t("console.enableClipboard")}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            api
              .enableClipboard(uuid)
              .then(onChanged)
              .catch((err: unknown) => notifyError(t("console.enableClipboard"), err));
          }}
        />
      )}
    </div>
  );
}

/** Over the firmware logo at start; clicks and keys go through to the guest. */
function BootSplash() {
  const { t } = useTranslation();
  return (
    <div className="console-overlay console-loading console-splash">
      <LoadingCubes message={t("console.starting")} />
    </div>
  );
}

/** Connects noVNC to screen; returns what closes it. */
function openScreen(
  screen: HTMLDivElement,
  uuid: string,
  setStatus: Dispatch<SetStateAction<Status>>,
  url: string,
  password?: string,
): () => void {
  const rfb = new RFB(screen, url, {
    shared: true,
    credentials: password === undefined ? undefined : { password },
    wsProtocols: ["binary", `kvmstudio.${getToken() ?? ""}`],
  });
  rfb.scaleViewport = true;
  rfb.focusOnClick = true;
  rfb.viewOnly = onlyLooks();
  rfb.background = "transparent";
  const mouse = followMouse(rfb, screen);
  const bridge = new ClipboardBridge(rfb, hostClipboard);
  const stopRepair = repairAfterMovement(rfb, () => isShared(uuid));
  const echo = quickEcho(rfb, screen);
  let locks: Locks | undefined;
  followLocks(rfb, (told) => {
    locks = told;
    updateConsole(uuid, { locks });
  });

  const timer = setTimeout(() => {
    setStatus((s) => (s === "connecting" ? "timeout" : s));
  }, CONNECT_TIMEOUT_MS);
  // noVNC asks the server for the console's size when resizeSession is set.
  const fitGuest = () => {
    if (!getAutofit() || rfb.viewOnly || isShared(uuid)) return;
    rfb.resizeSession = true;
    rfb.resizeSession = false;
  };
  let fitTimer: ReturnType<typeof setTimeout> | undefined;
  const scheduleFit = () => {
    clearTimeout(fitTimer);
    fitTimer = setTimeout(fitGuest, AUTOFIT_DELAY_MS);
  };
  const resizes = new ResizeObserver(scheduleFit);
  const stopAutofit = subscribeAutofit(scheduleFit);
  // Back to one person: the guest follows this window again. A request the
  // server held back while shared got no answer: noVNC must not wait for it.
  let wasShared = isShared(uuid);
  const stopViewers = subscribeViewers(() => {
    const shared = isShared(uuid);
    if (wasShared && !shared) {
      (rfb as unknown as { _pendingRemoteResize: boolean })._pendingRemoteResize = false;
      scheduleFit();
    }
    wasShared = shared;
  });
  const onConnect = () => {
    clearTimeout(timer);
    setStatus("connected");
    resizes.observe(screen);
    scheduleFit();
    registerConsole(uuid, {
      sendKeys: (keys) => {
        pressCombo((s, c, d) => rfb.sendKey(s, c, d), keys);
        echo.input();
      },
      grab: () => rfb.focus(),
      grabbed: false,
      locks,
    });
  };
  const onDisconnect = () => {
    clearTimeout(timer);
    unregisterConsole(uuid);
    setStatus((s) => (s === "timeout" ? s : "disconnected"));
  };
  const onClipboard = (e: Event) => {
    const text = (e as CustomEvent<{ text: string }>).detail.text;
    void bridge.fromGuest(text);
  };
  // The window gives the console the keys it keeps for itself (Windows).
  let taken = false;
  const takeKeys = (on: boolean) => {
    if (on === taken) return;
    taken = on;
    void window.pywebview?.api?.take_keys?.(on);
  };
  const onFocus = () => {
    updateConsole(uuid, { grabbed: true });
    takeKeys(!rfb.viewOnly);
    void bridge.toGuest();
  };
  const onBlur = (e: FocusEvent) => {
    if (screen.contains(e.relatedTarget as Node | null)) return;
    updateConsole(uuid, { grabbed: false });
    takeKeys(false);
    mouse.release();
    // noVNC lets the keys go when the window loses the focus, not when the rest
    // of the page takes it: Alt stayed down in the guest after Ctrl+Alt.
    (rfb as unknown as { _keyboard: { _allKeysUp(): void } })._keyboard._allKeysUp();
  };
  // Ctrl+Alt pressed and released alone gives the keyboard back to the host.
  let releasePending = false;
  const onKeyUp = (e: KeyboardEvent) => {
    if (releasePending && (e.key === "Control" || e.key === "Alt")) {
      releasePending = false;
      (document.activeElement as HTMLElement | null)?.blur();
    }
  };
  // Capture phase: runs before noVNC forwards the keystroke to the guest.
  const onKeyDown = (e: KeyboardEvent) => {
    releasePending = (e.key === "Alt" && e.ctrlKey) || (e.key === "Control" && e.altKey);
    if (e.ctrlKey && e.altKey && e.key === "Enter") {
      // Full screen key for the host (handled at the window level), not the guest.
      e.stopImmediatePropagation();
      return;
    }
    const key = pasteKey(e);
    if (!key) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    void (async () => {
      if (await bridge.toGuest()) await sleep(PASTE_DELAY_MS);
      // The modifier is already down on the guest side; replay the key itself.
      rfb.sendKey(key[0], key[1], true);
      rfb.sendKey(key[0], key[1], false);
    })();
  };

  rfb.addEventListener("connect", onConnect);
  rfb.addEventListener("disconnect", onDisconnect);
  rfb.addEventListener("clipboard", onClipboard);
  screen.addEventListener("focusin", onFocus);
  screen.addEventListener("focusout", onBlur);
  screen.addEventListener("keydown", onKeyDown, { capture: true });
  screen.addEventListener("keyup", onKeyUp, { capture: true });

  return () => {
    clearTimeout(timer);
    clearTimeout(fitTimer);
    resizes.disconnect();
    stopAutofit();
    stopViewers();
    stopRepair();
    echo.close();
    mouse.close();
    unregisterConsole(uuid);
    takeKeys(false);
    screen.removeEventListener("focusin", onFocus);
    screen.removeEventListener("focusout", onBlur);
    screen.removeEventListener("keydown", onKeyDown, { capture: true });
    screen.removeEventListener("keyup", onKeyUp, { capture: true });
    rfb.removeEventListener("connect", onConnect);
    rfb.removeEventListener("disconnect", onDisconnect);
    rfb.removeEventListener("clipboard", onClipboard);
    rfb.disconnect();
  };
}

/** Where a console connects, when it is not a VM of this computer; asked at each attempt. */
export type ConsoleSource = () => Promise<{ url: string; password: string }>;

export function VncScreen({
  uuid,
  source,
  splash = false,
  onConnected,
  onFiles,
  children,
}: {
  /** The VM, or whatever names this console. */
  uuid: string;
  source?: ConsoleSource;
  splash?: boolean;
  onConnected?: (connected: boolean) => void;
  /** Files of this computer dropped on the screen; null when a browser hides them. */
  onFiles?: (paths: string[] | null) => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const viewers = useViewers(uuid);
  const screenRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<Status>("connecting");
  const [attempt, setAttempt] = useState(0);
  const [dropping, setDropping] = useState(false);
  const paused = useHiddenFor(boxRef, PAUSE_HIDDEN_MS);

  useEffect(() => {
    const screen = screenRef.current;
    // Out of sight for a while: no stream (it connects again once shown).
    if (!screen || paused) return;
    setStatus("connecting");
    if (!source) return openScreen(screen, uuid, setStatus, consoleUrl(uuid));
    let close: (() => void) | undefined;
    let gone = false;
    source().then(
      ({ url, password }) => {
        if (!gone) close = openScreen(screen, uuid, setStatus, url, password);
      },
      () => !gone && setStatus("disconnected"),
    );
    return () => {
      gone = true;
      close?.();
    };
  }, [uuid, source, attempt, paused]);

  useEffect(() => {
    onConnected?.(status === "connected");
  }, [status, onConnected]);

  return (
    <div
      className={dropping ? "console drop-target" : "console"}
      ref={boxRef}
      {...(onFiles ? takesFiles(onFiles, setDropping) : {})}
    >
      <div className="console-screen" ref={screenRef} />
      {children}
      {status === "connected" && viewers > 1 && (
        <span className="console-viewers" role="status">
          <Users aria-hidden />
          {t("console.viewers", { count: viewers })}
          <span className="console-viewers-note">{t("console.sharedSize")}</span>
        </span>
      )}
      {splash && <BootSplash />}
      {!splash && !paused && status !== "connected" && (
        <div
          className={
            status === "connecting" ? "console-overlay console-loading" : "console-overlay"
          }
        >
          {status === "connecting" ? (
            <LoadingCubes message={t("console.connecting")} />
          ) : (
            <>
              <span>{status === "timeout" ? t("console.timeout") : t("console.disconnected")}</span>
              <button type="button" className="button" onClick={() => setAttempt((n) => n + 1)}>
                {t("console.reconnect")}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
