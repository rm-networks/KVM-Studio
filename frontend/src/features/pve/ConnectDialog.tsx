import { type FormEvent, useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Shield } from "../../icons";
import {
  ApiError,
  api,
  isEsxiId,
  isManagedId,
  isPluginId,
  pluginOf,
  type PeerInfo,
  type PveServer,
} from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { usePlugins } from "../plugins/pluginStore";
import {
  DEFAULT_PORT,
  ESXI_PORT,
  PDM_PORT,
  MAX_NAME,
  PEER_PORT,
  REALMS,
  fullUser,
  splitAddress,
  splitUser,
  typedRealm,
} from "./address";

type Kind = "pve" | "pdm" | "esxi" | "peer" | "plugin";
const PORTS = { pve: DEFAULT_PORT, pdm: PDM_PORT, esxi: ESXI_PORT, peer: PEER_PORT };
const USERS = { pve: "root", pdm: "root", esxi: "root", peer: "guest" };
const TEXTS = { pve: "pve", pdm: "pdm", esxi: "esxi", peer: "peers", plugin: "plugins" } as const;

interface Props {
  /** A server already known: only its password is asked. */
  server?: PveServer;
  /** Another KVM Studio already known, likewise. */
  peer?: PeerInfo;
  /** The address to propose for a new one. */
  host?: string;
  onConnected: (server: PveServer) => void;
  onPeer: (peer: PeerInfo) => void;
  onClose: () => void;
}

const REFUSED = ["keyring.nothing", "pve.login_failed", "peers.login_failed"];
const FINGERPRINT = /^([0-9A-F]{2}:){31}[0-9A-F]{2}$/;

/** File > Connect to Server: who signs in, then whether the server is the right one. */
export function ConnectDialog({ server, peer, host, onConnected, onPeer, onClose }: Props) {
  const { t } = useTranslation();
  const form = useId();
  const known = server ?? peer;
  const [kind, setKind] = useState<Kind>(
    peer
      ? "peer"
      : server && isPluginId(server.id)
        ? "plugin"
        : server && isEsxiId(server.id)
          ? "esxi"
          : server && isManagedId(server.id)
            ? "pdm"
            : "pve",
  );
  const types = usePlugins().filter((p) => p.server_type);
  const [chosen, setChosen] = useState(server ? pluginOf(server.id) : "");
  const type = types.find((p) => p.id === chosen)?.server_type ?? null;
  const port = kind === "plugin" ? (type?.port ?? 443) : PORTS[kind];
  // A plugin may sign in without one: with a key of the account.
  const noPassword = kind === "plugin" && type?.password === false;
  const [address, setAddress] = useState(
    known ? (known.port === port ? known.host : `${known.host}:${known.port}`) : (host ?? ""),
  );
  const proxmox = kind === "pve" || kind === "pdm";
  const before = proxmox && server ? splitUser(server.username) : null;
  const [username, setUsername] = useState(
    before?.user ?? server?.username ?? (peer ? peer.user || USERS.peer : USERS.pve),
  );
  const [realm, setRealm] = useState<string>(before?.realm ?? REALMS[0]);
  const typed = typedRealm(username);
  const [password, setPassword] = useState("");
  const [saved, setSaved] = useState(known?.saved ?? false);
  const [remember, setRemember] = useState(known?.saved ?? false);
  const [keyring, setKeyring] = useState(false);
  const [name, setName] = useState(known?.name ?? "");
  const [otp, setOtp] = useState("");
  const { notify } = useNotifier();
  const [askOtp, setAskOtp] = useState(false);
  // A certificate nobody vouches for: its fingerprint, and whether it replaced a known one.
  const [unknown, setUnknown] = useState<{ fingerprint: string; changed: boolean } | null>(null);
  const [accepted, setAccepted] = useState<string>();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.keyring().then(
      (state) => setKeyring(state.available),
      () => setKeyring(false),
    );
  }, []);

  const connect = (fingerprint = accepted) => {
    setBusy(true);
    setError(null);
    const to = {
      ...splitAddress(address, port),
      password,
      accepted_fingerprint: fingerprint ?? null,
      remember: keyring ? remember : null,
    };
    const again = { server: server?.id ?? null };
    const checked = <T extends PveServer | PeerInfo>(done: (on: T) => void) => {
      return async (on: T) => {
        const wanted = name.trim();
        if (keyring && remember && !on.saved) notify(on.host, t("keyring.notKept"));
        if (wanted !== on.name)
          await (kind === "peer" ? api.renamePeer(on.id, wanted) : api.pveRename(on.id, wanted));
        done({ ...on, name: wanted });
      };
    };
    (kind === "peer"
      ? api.connectPeer({ ...to, user: username }).then(checked(onPeer))
      : kind === "plugin"
        ? api
            .pluginConnect({ ...to, ...again, plugin: chosen, username, otp: null })
            .then(checked(onConnected))
        : kind === "esxi"
          ? api.esxiConnect({ ...to, ...again, username, otp: null }).then(checked(onConnected))
          : (kind === "pdm" ? api.pdmConnect : api.pveConnect)({
              ...to,
              ...again,
              username: fullUser(username, realm),
              otp: askOtp && otp ? otp : null,
            }).then(checked(onConnected))
    ).catch((err: unknown) => {
      setBusy(false);
      setUnknown(null);
      // The one kept does not do: ask for it.
      if (!password && err instanceof ApiError && REFUSED.includes(err.code)) setSaved(false);
      const failure = err instanceof ApiError ? err : new ApiError(0, "http.error", String(err));
      if (
        failure.code === "pve.unknown_certificate" ||
        (failure.code === "pve.certificate_changed" && FINGERPRINT.test(failure.detail))
      ) {
        setUnknown({
          fingerprint: failure.detail,
          changed: failure.code === "pve.certificate_changed",
        });
      } else if (failure.code === "pve.otp_required") setAskOtp(true);
      else setError(failure);
    });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (unknown) {
      setAccepted(unknown.fingerprint);
      connect(unknown.fingerprint);
    } else connect();
  };
  const account = proxmox ? fullUser(username, realm) : username.trim();
  // The password kept is the one of the account it was given with.
  const kept = saved && (!server || account === server.username);
  const ready =
    address.trim() &&
    username.trim() &&
    (password || kept || noPassword) &&
    (!askOtp || otp) &&
    !busy;

  return (
    <Dialog
      open
      width={500}
      onOpenChange={(open) => !open && onClose()}
      title={t("pve.connectTitle")}
      buttons={
        <>
          <button
            type="submit"
            form={form}
            className={unknown?.changed ? "button button-danger" : "button button-primary"}
            disabled={!ready}
          >
            {t(busy ? "pve.connecting" : unknown ? "pve.trust" : "pve.connect")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      <form id={form} onSubmit={submit}>
        {unknown ? (
          <>
            <div className={unknown.changed ? "note note-error" : "note note-warn"} role="alert">
              <Shield aria-hidden />
              <span>
                {t(unknown.changed ? "pve.certificateChanged" : "pve.certificateUnknown", {
                  host: address,
                })}
              </span>
            </div>
            <p className="mono">{unknown.fingerprint}</p>
            <p className="muted">
              {t(
                proxmox
                  ? "pve.certificateHint"
                  : `${kind === "plugin" ? "plugins" : "esxi"}.certificateHint`,
              )}
            </p>
          </>
        ) : (
          <>
            {error && <ErrorMessage error={error} />}
            {!known &&
              (["pve", "pdm", "esxi", "peer"] as const).map((id) => (
                <label key={id} className="check">
                  <input
                    type="radio"
                    name={`${form}-kind`}
                    checked={kind === id}
                    onChange={() => {
                      setKind(id);
                      setUsername(USERS[id]);
                      setAccepted(undefined);
                      setError(null);
                    }}
                  />
                  {t(`${TEXTS[id]}.kind`)}
                </label>
              ))}
            {!known &&
              types.map((plugin) => (
                <label key={plugin.id} className="check">
                  <input
                    type="radio"
                    name={`${form}-kind`}
                    checked={kind === "plugin" && chosen === plugin.id}
                    onChange={() => {
                      setKind("plugin");
                      setChosen(plugin.id);
                      setUsername(plugin.server_type?.username ?? "");
                      setAccepted(undefined);
                      setError(null);
                    }}
                  />
                  {plugin.server_type?.name}
                </label>
              ))}
            <p>{t(`${TEXTS[kind]}.intro`)}</p>
            <div className="form">
              <label htmlFor={`${form}-host`}>{t("pve.address")}</label>
              <input
                id={`${form}-host`}
                type="text"
                value={address}
                placeholder={t(`${TEXTS[kind]}.addressExample`)}
                disabled={known !== undefined}
                onChange={(e) => setAddress(e.target.value)}
              />
              <label htmlFor={`${form}-name`}>{t("pve.displayName")}</label>
              <input
                id={`${form}-name`}
                type="text"
                value={name}
                placeholder={splitAddress(address, port).host}
                maxLength={MAX_NAME}
                autoComplete="off"
                onChange={(e) => setName(e.target.value)}
              />
              <label htmlFor={`${form}-user`}>{t("pve.username")}</label>
              <input
                id={`${form}-user`}
                type="text"
                value={username}
                autoComplete="username"
                onChange={(e) => setUsername(e.target.value)}
              />
              {!noPassword && (
                <>
                  <label htmlFor={`${form}-password`}>
                    {t(
                      kind === "peer"
                        ? "peers.password"
                        : proxmox && username.includes("!")
                          ? "pve.secret"
                          : "pve.password",
                    )}
                  </label>
                  <input
                    id={`${form}-password`}
                    type="password"
                    value={password}
                    placeholder={kept ? t("keyring.kept") : ""}
                    autoComplete="current-password"
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </>
              )}
              {proxmox && (
                <>
                  <label htmlFor={`${form}-realm`}>{t("pve.realm")}</label>
                  <select
                    id={`${form}-realm`}
                    value={typed ?? realm}
                    disabled={typed !== null}
                    onChange={(e) => setRealm(e.target.value)}
                  >
                    {REALMS.map((id) => (
                      <option key={id} value={id}>
                        {t(`pve.realms.${id}`)}
                      </option>
                    ))}
                    {typed !== null && !REALMS.some((id) => id === typed) && (
                      <option value={typed}>{typed}</option>
                    )}
                  </select>
                </>
              )}
              {askOtp && (
                <>
                  <label htmlFor={`${form}-otp`}>{t("pve.otp")}</label>
                  <input
                    id={`${form}-otp`}
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    value={otp}
                    autoFocus
                    onChange={(e) => setOtp(e.target.value)}
                  />
                </>
              )}
            </div>
            {keyring && !noPassword && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={remember}
                  onChange={(e) => setRemember(e.target.checked)}
                />
                {t("keyring.remember")}
              </label>
            )}
            <p className="muted">{t(remember ? "keyring.hint" : `${TEXTS[kind]}.hint`)}</p>
          </>
        )}
      </form>
    </Dialog>
  );
}
