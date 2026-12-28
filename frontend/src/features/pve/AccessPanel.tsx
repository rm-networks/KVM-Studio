import { type ReactNode, useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type ApiError,
  api,
  type PveAccess,
  type PvePermission,
  isEsxiId,
  type PveServer,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Dialog } from "../../components/Dialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { shownName } from "./address";
import { asError } from "./useNode";

const MIN_PASSWORD = 8;
const ROOT = "root@pam";
/** Accounts an ESXi server needs for itself. */
const ESXI_OWN = ["root", "dcui", "vpxuser"];
const isOwn = (server: PveServer, user: string) =>
  isEsxiId(server.id) ? ESXI_OWN.includes(user) : user === ROOT;

/** A few fields and a button that asks the server. */
function AskDialog({
  title,
  ready,
  onSave,
  onClose,
  children,
}: {
  title: string;
  ready: boolean;
  onSave: () => Promise<unknown>;
  onClose: () => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const save = () => {
    setBusy(true);
    onSave().catch((err: unknown) => {
      setBusy(false);
      setError(asError(err));
    });
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={title.replace("…", "")}
      buttons={
        <>
          <button
            type="button"
            className="button button-primary"
            disabled={busy || !ready}
            onClick={save}
          >
            {t("common.ok")}
          </button>
          <button type="button" className="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
        </>
      }
    >
      {error && <ErrorMessage error={error} />}
      {children}
    </Dialog>
  );
}

interface AskProps {
  server: PveServer;
  onDone: () => void;
  onClose: () => void;
}

function PoolDialog({ server, onDone, onClose }: AskProps) {
  const { t } = useTranslation();
  const [id, setId] = useState("");
  const [comment, setComment] = useState("");
  return (
    <AskDialog
      title={t("access.newPool")}
      ready={id.trim() !== ""}
      onSave={() => api.pveCreatePool(server.id, id.trim(), comment).then(onDone)}
      onClose={onClose}
    >
      <div className="form">
        <label htmlFor="pool-id">{t("pve.name")}</label>
        <input id="pool-id" type="text" value={id} onChange={(e) => setId(e.target.value)} />
        <label htmlFor="pool-comment">{t("access.comment")}</label>
        <input
          id="pool-comment"
          type="text"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
      </div>
    </AskDialog>
  );
}

function UserDialog({ server, onDone, onClose }: AskProps) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [comment, setComment] = useState("");
  return (
    <AskDialog
      title={t("access.newUser")}
      ready={name.trim() !== "" && password.length >= MIN_PASSWORD}
      onSave={() => api.pveCreateUser(server.id, name.trim(), password, comment).then(onDone)}
      onClose={onClose}
    >
      <div className="form">
        <label htmlFor="user-name">{t("access.user")}</label>
        <input
          id="user-name"
          type="text"
          autoComplete="off"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <label htmlFor="user-password">{t("pve.password")}</label>
        <input
          id="user-password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <label htmlFor="user-comment">{t("access.comment")}</label>
        <input
          id="user-comment"
          type="text"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
      </div>
      <p className="muted">
        {t(isEsxiId(server.id) ? "access.userHintEsxi" : "access.userHint", { min: MIN_PASSWORD })}
      </p>
    </AskDialog>
  );
}

function PermissionDialog({ server, access, onDone, onClose }: AskProps & { access: PveAccess }) {
  const { t } = useTranslation();
  const users = access.users.filter((u) => !isOwn(server, u.id));
  const paths = [
    "/",
    ...access.pools.map((p) => `/pool/${p.id}`),
    ...access.members.map((m) => `/vms/${m.vmid}`),
  ];
  const [who, setWho] = useState(users[0]?.id ?? "");
  const [path, setPath] = useState(paths[1] ?? "/");
  const [role, setRole] = useState(
    ["PVEVMUser", "ReadOnly"].find((r) => access.roles.includes(r)) ?? access.roles[0] ?? "",
  );
  const names = new Map(access.members.map((m) => [`/vms/${m.vmid}`, m.name]));
  return (
    <AskDialog
      title={t("access.newPermission")}
      ready={who !== "" && role !== ""}
      onSave={() =>
        api
          .pveSetPermission(server.id, { path, kind: "user", who, role, propagate: true }, true)
          .then(onDone)
      }
      onClose={onClose}
    >
      <div className="form">
        <label htmlFor="perm-who">{t("access.user")}</label>
        <select id="perm-who" value={who} onChange={(e) => setWho(e.target.value)}>
          {users.map((u) => (
            <option key={u.id}>{u.id}</option>
          ))}
        </select>
        <label htmlFor="perm-path">{t("access.path")}</label>
        <select id="perm-path" value={path} onChange={(e) => setPath(e.target.value)}>
          {paths.map((p) => (
            <option key={p} value={p}>
              {p === "/" ? t("access.everything") : names.has(p) ? `${p} (${names.get(p)})` : p}
            </option>
          ))}
        </select>
        <label htmlFor="perm-role">{t("access.role")}</label>
        <select id="perm-role" value={role} onChange={(e) => setRole(e.target.value)}>
          {access.roles.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
      </div>
      <p className="muted">
        {t(isEsxiId(server.id) ? "access.permissionHintEsxi" : "access.permissionHint")}
      </p>
    </AskDialog>
  );
}

type Removal =
  | { kind: "pool"; name: string }
  | { kind: "user"; name: string }
  | { kind: "permission"; name: string; permission: PvePermission };

/** Pools, users and permissions of a server. An ESXi one has no pools, and its users no switch. */
export function AccessPanel({ server }: { server: PveServer }) {
  const { t } = useTranslation();
  const { notifyError } = useNotifier();
  const [access, setAccess] = useState<PveAccess | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [asking, setAsking] = useState<"pool" | "user" | "permission" | null>(null);
  const [filling, setFilling] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Removal | null>(null);
  const load = useCallback(
    () => api.pveAccess(server.id).then(setAccess, (err: unknown) => setError(asError(err))),
    [server.id],
  );
  useEffect(() => void load(), [load]);

  if (error) return <ErrorMessage error={error} />;
  if (!access) return <p>{t("library.loading")}</p>;
  const done = () => {
    setAsking(null);
    void load();
  };
  const change = (what: string, asked: Promise<unknown>) =>
    asked.then(load, (err: unknown) => notifyError(what, err));
  const remove = (what: Removal) =>
    (what.kind === "pool"
      ? api.pveDeletePool(server.id, what.name)
      : what.kind === "user"
        ? api.pveDeleteUser(server.id, what.name)
        : api.pveSetPermission(server.id, what.permission, false)
    ).then(load);
  // The users of a vCenter server come from its directory.
  const makesUsers = server.manager !== "vcenter";
  const mine = server.username.split("!")[0];
  const ask = { server, onDone: done, onClose: () => setAsking(null) };
  return (
    <>
      {!isEsxiId(server.id) && (
        <section className="usage">
          <h2 className="usage-title">{t("access.pools")}</h2>
          <table className="table">
            <tbody>
              {access.pools.map((pool) => {
                const inside = access.members.filter((m) => m.pool === pool.id);
                return (
                  <tr key={pool.id}>
                    <td>{pool.id}</td>
                    <td className="muted">{pool.comment}</td>
                    <td>{inside.map((m) => m.name).join(", ") || t("access.empty")}</td>
                    <td>
                      <div className="server-buttons">
                        <button
                          type="button"
                          className="button"
                          onClick={() => setFilling(pool.id)}
                        >
                          {t("access.members")}
                        </button>
                        <button
                          type="button"
                          className="button"
                          disabled={inside.length > 0}
                          onClick={() => setRemoving({ kind: "pool", name: pool.id })}
                        >
                          {t("esxi.delete")}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <button type="button" className="button" onClick={() => setAsking("pool")}>
            {t("access.newPool")}
          </button>
        </section>
      )}
      <section className="usage">
        <h2 className="usage-title">{t("access.users")}</h2>
        <table className="table">
          <tbody>
            {access.users.map((user) => {
              const fixed = !makesUsers || isOwn(server, user.id) || user.id === mine;
              return (
                <tr key={user.id}>
                  <td>{user.id}</td>
                  <td className="muted">{user.comment}</td>
                  <td>
                    {!isEsxiId(server.id) && (
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={user.enabled}
                          disabled={fixed}
                          onChange={(e) =>
                            void change(
                              user.id,
                              api.pveEnableUser(server.id, user.id, e.target.checked),
                            )
                          }
                        />
                        {t("access.enabled")}
                      </label>
                    )}
                  </td>
                  <td>
                    {!fixed && (
                      <button
                        type="button"
                        className="button"
                        onClick={() => setRemoving({ kind: "user", name: user.id })}
                      >
                        {t("esxi.delete")}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {makesUsers && (
          <button type="button" className="button" onClick={() => setAsking("user")}>
            {t("access.newUser")}
          </button>
        )}
      </section>
      <section className="usage">
        <h2 className="usage-title">{t("access.permissions")}</h2>
        <table className="table">
          <tbody>
            {access.permissions.map((p) => (
              <tr key={`${p.path} ${p.kind} ${p.who} ${p.role}`}>
                <td>{p.who}</td>
                <td>{p.path === "/" ? t("access.everything") : p.path}</td>
                <td>{p.role}</td>
                <td>
                  {!(isEsxiId(server.id) && isOwn(server, p.who)) && (
                    <button
                      type="button"
                      className="button"
                      onClick={() =>
                        setRemoving({
                          kind: "permission",
                          name: `${p.who}, ${p.role}`,
                          permission: p,
                        })
                      }
                    >
                      {t("access.withdraw")}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <button
          type="button"
          className="button"
          disabled={access.users.every((u) => isOwn(server, u.id))}
          onClick={() => setAsking("permission")}
        >
          {t("access.newPermission")}
        </button>
      </section>
      {asking === "pool" && <PoolDialog {...ask} />}
      {asking === "user" && <UserDialog {...ask} />}
      {asking === "permission" && <PermissionDialog {...ask} access={access} />}
      {filling && (
        <Dialog
          open
          onOpenChange={(open) => !open && setFilling(null)}
          title={t("access.membersTitle", { pool: filling })}
          buttons={
            <button
              type="button"
              className="button button-primary"
              onClick={() => setFilling(null)}
            >
              {t("common.close")}
            </button>
          }
        >
          <p className="muted">{t("access.membersHint")}</p>
          {access.members.map((m) => (
            <label key={m.vmid} className="check">
              <input
                type="checkbox"
                checked={m.pool === filling}
                onChange={(e) =>
                  void change(
                    m.name,
                    api.pveSetMember(server.id, filling, m.vmid, e.target.checked),
                  )
                }
              />
              {m.pool && m.pool !== filling
                ? `${m.name} (${m.vmid}, ${m.pool})`
                : `${m.name} (${m.vmid})`}
            </label>
          ))}
        </Dialog>
      )}
      {removing && (
        <ConfirmDialog
          title={t(`access.remove.${removing.kind}`)}
          confirmLabel={t(`access.remove.${removing.kind}`)}
          onConfirm={() => remove(removing)}
          onClose={() => setRemoving(null)}
        >
          <p>
            {t(`access.removeConfirm.${removing.kind}`, {
              name: removing.name,
              host: shownName(server),
            })}
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
