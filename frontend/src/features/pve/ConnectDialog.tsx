import { ShieldAlert } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api, type PeerInfo, type PveServer } from "../../api/client";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { DEFAULT_PORT, PEER_PORT, splitAddress } from "./address";

interface Props {
  /** A server already known: only its password is asked. */
  server?: PveServer;
  /** Another KVM Studio already known, likewise. */
  peer?: PeerInfo;
  onConnected: (server: PveServer) => void;
  onPeer: (peer: PeerInfo) => void;
  onClose: () => void;
}

const FINGERPRINT = /^([0-9A-F]{2}:){31}[0-9A-F]{2}$/;

/** File > Connect to Server: who signs in, then whether the server is the right one. */
export function ConnectDialog({ server, peer, onConnected, onPeer, onClose }: Props) {
  const { t } = useTranslation();
  const form = useId();
  const known = server ?? peer;
  const [kind, setKind] = useState<"pve" | "peer">(peer ? "peer" : "pve");
  const port = kind === "peer" ? PEER_PORT : DEFAULT_PORT;
  const [address, setAddress] = useState(
    known ? (known.port === port ? known.host : `${known.host}:${known.port}`) : "",
  );
  const [username, setUsername] = useState(server?.username ?? "root@pam");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [askOtp, setAskOtp] = useState(false);
  // A certificate nobody vouches for: its fingerprint, and whether it replaced a known one.
  const [unknown, setUnknown] = useState<{ fingerprint: string; changed: boolean } | null>(null);
  const [accepted, setAccepted] = useState<string>();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const connect = (fingerprint = accepted) => {
    setBusy(true);
    setError(null);
    const to = {
      ...splitAddress(address, port),
      password,
      accepted_fingerprint: fingerprint ?? null,
    };
    (kind === "peer"
      ? api.connectPeer(to).then(onPeer)
      : api.pveConnect({ ...to, username, otp: askOtp && otp ? otp : null }).then(onConnected)
    ).catch((err: unknown) => {
      setBusy(false);
      setUnknown(null);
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
  const ready =
    address.trim() && (kind === "peer" || username.trim()) && password && (!askOtp || otp) && !busy;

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
              <ShieldAlert aria-hidden />
              <span>
                {t(unknown.changed ? "pve.certificateChanged" : "pve.certificateUnknown", {
                  host: address,
                })}
              </span>
            </div>
            <p className="mono">{unknown.fingerprint}</p>
            <p className="muted">{t("pve.certificateHint")}</p>
          </>
        ) : (
          <>
            {error && <ErrorMessage error={error} />}
            {!known &&
              (["pve", "peer"] as const).map((id) => (
                <label key={id} className="check">
                  <input
                    type="radio"
                    name={`${form}-kind`}
                    checked={kind === id}
                    onChange={() => {
                      setKind(id);
                      setAccepted(undefined);
                      setError(null);
                    }}
                  />
                  {t(id === "peer" ? "peers.kind" : "pve.kind")}
                </label>
              ))}
            <p>{t(kind === "peer" ? "peers.intro" : "pve.connectIntro")}</p>
            <div className="form">
              <label htmlFor={`${form}-host`}>{t("pve.address")}</label>
              <input
                id={`${form}-host`}
                type="text"
                value={address}
                placeholder={t(kind === "peer" ? "peers.addressExample" : "pve.addressExample")}
                disabled={known !== undefined}
                onChange={(e) => setAddress(e.target.value)}
              />
              {kind === "pve" && (
                <>
                  <label htmlFor={`${form}-user`}>{t("pve.username")}</label>
                  <input
                    id={`${form}-user`}
                    type="text"
                    value={username}
                    autoComplete="off"
                    disabled={server !== undefined}
                    onChange={(e) => setUsername(e.target.value)}
                  />
                </>
              )}
              <label htmlFor={`${form}-password`}>
                {t(
                  kind === "peer"
                    ? "peers.password"
                    : username.includes("!")
                      ? "pve.secret"
                      : "pve.password",
                )}
              </label>
              <input
                id={`${form}-password`}
                type="password"
                value={password}
                autoComplete="off"
                onChange={(e) => setPassword(e.target.value)}
              />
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
            <p className="muted">{t(kind === "peer" ? "peers.hint" : "pve.connectHint")}</p>
          </>
        )}
      </form>
    </Dialog>
  );
}
