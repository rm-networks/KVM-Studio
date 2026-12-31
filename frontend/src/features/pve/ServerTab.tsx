import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type ApiError,
  api,
  isEsxiId,
  isManagedId,
  isPluginId,
  pveSocketPath,
  type PveLogRow,
  type PveServer,
  type PveTask,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { useNotifier } from "../../components/notifier";
import { socketUrl } from "../console/socketUrl";
import { TerminalView } from "../console/SerialConsole";
import { PluginButtons } from "../plugins/PluginButtons";
import { AccessPanel } from "./AccessPanel";
import { BackupsPanel } from "./BackupsPanel";
import { PluginServerTab } from "../plugins/PluginServerTab";
import { takesFiles, usePastedFiles } from "../../platform/hostFiles";
import { features } from "../../platform/features";
import { shownName } from "./address";
import { EsxiNetworks } from "./EsxiNetworks";
import { ImagesPanel } from "./ImagesPanel";
import { ManagerTab } from "./ManagerTab";
import { NetworksPanel } from "./NetworksPanel";
import { usePve } from "./pveContext";
import { StoragePanel } from "./StoragePanel";
import { UsageView } from "./UsageView";
import { useUsage } from "./useUsage";
import { asError } from "./useNode";
import "../vm/VmTab.css";
import "../vm-settings/VmSettings.css";
import "./ServerTab.css";

const REFRESH_MS = 3000;
const PANELS = [
  "summary",
  "storage",
  "networks",
  "images",
  "backups",
  "access",
  "tasks",
  "log",
  "shell",
] as const;
type Panel = (typeof PANELS)[number];
/** The shell of an ESXi server is a terminal of this computer. */
const panelsOf = (server: PveServer) =>
  PANELS.filter((p) => {
    // What a Datacenter Manager hands on.
    if (isManagedId(server.id)) return p === "summary" || p === "tasks" || p === "shell";
    if (!isEsxiId(server.id)) return true;
    // An account of a vCenter server does not open the shell of its hosts.
    return p === "shell" ? features().ssh_terminal && !server.manager : p !== "backups";
  });

/** Storages that hold files: only those can take a disk image to import. */
const FILE_STORAGES = ["dir", "nfs", "cifs", "btrfs", "cephfs"];

interface PanelProps {
  server: PveServer;
  node: string;
}

function Summary({
  server,
  node,
  active,
  onStorage,
}: PanelProps & { active: boolean; onStorage: (storage: string) => void }) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const read = useCallback(() => api.pveUsage(server.id, node), [server.id, node]);
  const { usage, error } = useUsage(read, active);
  const acceptImports = (storage: string) =>
    api.pveAcceptImports(server.id, storage).then(
      () => notify(t("pve.importsAccepted", { storage })),
      (err: unknown) => notifyError(t("pve.acceptImports"), err),
    );

  if (!usage) return error ? <ErrorMessage error={error} /> : <p>{t("library.loading")}</p>;
  const imports = usage.storages.some((s) => s.content.includes("import"));
  const candidate = isManagedId(server.id)
    ? undefined
    : usage.storages.find((s) => FILE_STORAGES.includes(s.type));
  return (
    <>
      {error && <ErrorMessage error={error} />}
      <UsageView
        name={node}
        usage={usage}
        onStorage={isManagedId(server.id) ? undefined : onStorage}
        version={t(isEsxiId(server.id) ? "esxi.versionValue" : "pve.versionValue", {
          version: usage.version,
        })}
      >
        {!imports && candidate && (
          <tr>
            <td>{t("pve.imports")}</td>
            <td>
              <p className="muted">{t("pve.importsOff")}</p>
              <button
                type="button"
                className="button"
                onClick={() => void acceptImports(candidate.name)}
              >
                {t("pve.acceptImportsOn", { storage: candidate.name })}
              </button>
            </td>
          </tr>
        )}
      </UsageView>
    </>
  );
}

function Progress({ value }: { value: number | null }) {
  const { t } = useTranslation();
  return (
    <span className="task-progress">
      {value === null ? (
        t("pve.taskRunning")
      ) : (
        <>
          <progress value={value} aria-label={t("pve.taskRunning")} />
          {`${Math.floor(value * 100)} %`}
        </>
      )}
    </span>
  );
}

function Tasks({ server, node }: PanelProps) {
  const { t, i18n } = useTranslation();
  // The server names a VM by its number alone.
  const names = new Map(
    usePve()
      ?.vms.get(server.id)
      ?.map((vm) => [`${vm.vmid}`, vm.name]),
  );
  const [tasks, setTasks] = useState<PveTask[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    let gone = false;
    const read = () =>
      api.pveTasks(server.id, node).then(
        (found) => {
          if (gone) return;
          setTasks(found);
          setError(null);
        },
        (err: unknown) => !gone && setError(asError(err)),
      );
    void read();
    const timer = setInterval(() => void read(), REFRESH_MS);
    return () => {
      gone = true;
      clearInterval(timer);
    };
  }, [server.id, node]);
  if (error) return <ErrorMessage error={error} />;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>{t("pve.taskStart")}</th>
          <th>{t("pve.taskKind")}</th>
          <th>{t("pve.taskTarget")}</th>
          <th>{t("pve.taskUser")}</th>
          <th>{t("pve.taskState")}</th>
        </tr>
      </thead>
      <tbody>
        {tasks?.map((task) => (
          <tr key={task.id}>
            <td>
              {new Date(task.started * 1000).toLocaleString(i18n.language, {
                dateStyle: "short",
                timeStyle: "medium",
              })}
            </td>
            <td title={task.kind}>{t(`pve.task.${task.kind}`, { defaultValue: task.kind })}</td>
            <td>
              {names.has(task.target) ? `${task.target} (${names.get(task.target)})` : task.target}
            </td>
            <td>{task.user}</td>
            <td>{task.ended === null ? <Progress value={task.progress} /> : task.status}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The events of an ESXi server, or the system journal of a Proxmox VE one. */
function Log({ server, node }: PanelProps) {
  const { t, i18n } = useTranslation();
  const [rows, setRows] = useState<PveLogRow[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [wanted, setWanted] = useState("");
  const [round, setRound] = useState(0);
  useEffect(() => {
    let gone = false;
    api.pveLog(server.id, node).then(
      (found) => {
        if (gone) return;
        setRows(found);
        setError(null);
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [server.id, node, round]);
  if (error) return <ErrorMessage error={error} />;
  if (!rows) return <p>{t("library.loading")}</p>;
  const search = wanted.trim().toLowerCase();
  const shown = rows.filter((row) =>
    [row.text, row.user, row.target].some((part) => part.toLowerCase().includes(search)),
  );
  const dated = rows.some((row) => row.time !== null);
  return (
    <>
      <div className="server-log-tools">
        <input
          type="search"
          aria-label={t("library.search")}
          placeholder={t("library.search")}
          value={wanted}
          onChange={(e) => setWanted(e.target.value)}
        />
        <button type="button" className="button" onClick={() => setRound(round + 1)}>
          {t("pve.logRefresh")}
        </button>
      </div>
      {dated ? (
        <table className="table">
          <thead>
            <tr>
              <th>{t("pve.logDate")}</th>
              <th>{t("pve.taskTarget")}</th>
              <th>{t("pve.taskUser")}</th>
              <th>{t("pve.logText")}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={i}>
                <td>
                  {row.time !== null &&
                    new Date(row.time * 1000).toLocaleString(i18n.language, {
                      dateStyle: "short",
                      timeStyle: "medium",
                    })}
                </td>
                <td>{row.target}</td>
                <td>{row.user}</td>
                <td>{row.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <pre className="server-log">{shown.map((row) => row.text).join("\n")}</pre>
      )}
    </>
  );
}

function Shell({ server, node }: PanelProps) {
  const id = server.id;
  const source = useCallback(async () => {
    const { key } = await api.pveShell(id, node);
    return socketUrl(pveSocketPath(id, key));
  }, [id, node]);
  return <TerminalView source={source} sized />;
}

/** A server: how busy it is, and what is done on the server itself. */
export function ServerTab({ server, active }: { server: PveServer | null; active: boolean }) {
  const { t } = useTranslation();
  const pve = usePve();
  const [found, setNodes] = useState<string[]>();
  const nodes = found ?? [];
  const [chosen, setChosen] = useState("");
  // A host clicked in the library.
  const wanted = server ? pve?.asked.get(server.id) : undefined;
  const [followed, setFollowed] = useState<typeof wanted>();
  if (wanted && wanted !== followed) {
    setFollowed(wanted);
    setChosen(wanted.host);
  }
  const [panel, setPanel] = useState<Panel>("summary");
  const [storage, setStorage] = useState("");
  // Kept once opened: leaving the tab must not end what runs in the shell.
  const [dropping, setDropping] = useState(false);
  const [shell, setShell] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [confirming, setConfirming] = useState<"reboot" | "shutdown" | null>(null);
  const id =
    server?.connected && !isPluginId(server.id) && server.manager !== "pdm" ? server.id : null;
  // Those of a vCenter server come and go.
  const hosts = server?.hosts.join();

  useEffect(() => {
    if (!id) return;
    let gone = false;
    api.pveNodes(id).then(
      (list) => {
        if (gone) return;
        setNodes(list);
        setError(null);
      },
      (err: unknown) => !gone && setError(asError(err)),
    );
    return () => {
      gone = true;
    };
  }, [id, hosts]);

  const takes = id !== null && !isManagedId(id) && panel !== "shell";
  usePastedFiles(active && takes, (paths) => server && pve?.sendFiles(server, paths));

  if (!server || !pve) return <div className="vm-tab-note">{t("pve.serverGone")}</div>;
  if (!server.connected) {
    return (
      <div className="vm-summary">
        <h1 className="vm-summary-name">{shownName(server)}</h1>
        <p className="vm-summary-state">{t("pve.disconnected")}</p>
        <button type="button" className="button" onClick={() => pve.connect(server)}>
          {t("pve.connectAgain")}
        </button>
      </div>
    );
  }
  if (isPluginId(server.id)) return <PluginServerTab server={server} />;
  if (server.manager === "pdm") return <ManagerTab server={server} />;
  const node = nodes.includes(chosen) ? chosen : (nodes[0] ?? "");
  const shown = { server, node };
  const esxi = isEsxiId(server.id);
  return (
    <div
      className={dropping ? "server-tab drop-target" : "server-tab"}
      {...(takes ? takesFiles((paths) => pve.sendFiles(server, paths), setDropping) : {})}
    >
      <div className="server-head">
        <h1 title={server.host}>{shownName(server)}</h1>
        {nodes.length > 1 ? (
          <select
            aria-label={t("pve.node")}
            value={node}
            onChange={(e) => setChosen(e.target.value)}
          >
            {nodes.map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        ) : (
          <span className="muted">{node}</span>
        )}
        <div className="server-buttons">
          {!isManagedId(server.id) && (
            <button
              type="button"
              className="button"
              disabled={found?.length === 0}
              onClick={() => pve.create(server)}
            >
              {t("menu.newVm")}
            </button>
          )}
          <button
            type="button"
            className="button"
            disabled={!node}
            onClick={() => setConfirming("reboot")}
          >
            {t("pve.reboot")}
          </button>
          <button
            type="button"
            className="button"
            disabled={!node}
            onClick={() => setConfirming("shutdown")}
          >
            {t("pve.shutdown")}
          </button>
          <PluginButtons server={server} />
        </div>
      </div>
      <div className="settings-tabs" role="tablist">
        {panelsOf(server).map((p) => (
          <button
            key={p}
            type="button"
            role="tab"
            aria-selected={panel === p}
            className="settings-tab"
            onClick={() => {
              setPanel(p);
              if (p === "shell") setShell(true);
            }}
          >
            {t(`pve.panel.${p}`)}
          </button>
        ))}
      </div>
      {error && <ErrorMessage error={error} />}
      {found?.length === 0 && <p className="muted">{t("errors.esxi.no_host")}</p>}
      {node && (
        <>
          {panel !== "shell" && (
            <div className="server-body" key={node}>
              {panel === "summary" && (
                <Summary
                  {...shown}
                  active={active}
                  onStorage={(name) => {
                    setStorage(name);
                    setPanel("storage");
                  }}
                />
              )}
              {panel === "storage" && (
                <StoragePanel {...shown} active={active} chosen={storage} onChoose={setStorage} />
              )}
              {panel === "networks" &&
                (esxi ? <EsxiNetworks {...shown} /> : <NetworksPanel {...shown} />)}
              {panel === "images" && <ImagesPanel {...shown} />}
              {panel === "backups" && <BackupsPanel {...shown} />}
              {panel === "access" && <AccessPanel server={server} />}
              {panel === "tasks" && active && <Tasks {...shown} />}
              {panel === "log" && <Log {...shown} />}
            </div>
          )}
          {shell && (
            <div className="server-body server-shell" hidden={panel !== "shell"}>
              <Shell key={node} {...shown} />
            </div>
          )}
        </>
      )}
      {confirming && (
        <ConfirmDialog
          title={t(`pve.${confirming}`)}
          confirmLabel={t(`pve.${confirming}`)}
          onConfirm={() => api.pveNodePower(server.id, node, confirming)}
          onClose={() => setConfirming(null)}
        >
          <p>{t(`pve.${confirming}Confirm`, { node })}</p>
        </ConfirmDialog>
      )}
    </div>
  );
}
