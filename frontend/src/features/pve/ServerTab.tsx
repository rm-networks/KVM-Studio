import { Cpu, Database, HardDrive, MemoryStick } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type ApiError,
  api,
  isEsxiId,
  pveSocketPath,
  type PveLogRow,
  type PveServer,
  type PveTask,
  type PveUsage,
} from "../../api/client";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Meter } from "../../components/Meter";
import { useCoresOf } from "../../components/useCoresOf";
import { useSizeOf } from "../../components/useSizeOf";
import { useNotifier } from "../../components/notifier";
import { socketUrl } from "../console/socketUrl";
import { TerminalView } from "../console/SerialConsole";
import { AccessPanel } from "./AccessPanel";
import { EsxiNetworks } from "./EsxiNetworks";
import { ImagesPanel } from "./ImagesPanel";
import { NetworksPanel } from "./NetworksPanel";
import { usePve } from "./pveContext";
import { asError } from "./useNode";
import "../vm/VmTab.css";
import "../vm-settings/VmSettings.css";
import "./ServerTab.css";

const REFRESH_MS = 3000;
const PANELS = ["summary", "networks", "images", "access", "tasks", "log", "shell"] as const;
type Panel = (typeof PANELS)[number];
/** An ESXi server gives no shell, and its accounts are managed in its own page. */
const ESXI_PANELS: readonly Panel[] = PANELS.filter((p) => p !== "shell" && p !== "access");

/** Storages that hold files: only those can take a disk image to import. */
const FILE_STORAGES = ["dir", "nfs", "cifs", "btrfs", "cephfs"];

interface PanelProps {
  server: PveServer;
  node: string;
}

function Summary({ server, node, active }: PanelProps & { active: boolean }) {
  const { t } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const size = useSizeOf();
  const cores = useCoresOf();
  const [usage, setUsage] = useState<PveUsage | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (!active) return;
    let gone = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = async () => {
      if (document.visibilityState !== "hidden") {
        try {
          const found = await api.pveUsage(server.id, node);
          if (gone) return;
          setUsage(found);
          setError(null);
        } catch (err) {
          if (gone) return;
          setError(asError(err));
        }
      }
      timer = setTimeout(() => void read(), REFRESH_MS);
    };
    void read();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [server.id, node, active]);

  const acceptImports = (storage: string) =>
    api.pveAcceptImports(server.id, storage).then(
      () => notify(t("pve.importsAccepted", { storage })),
      (err: unknown) => notifyError(t("pve.acceptImports"), err),
    );

  if (!usage) return error ? <ErrorMessage error={error} /> : <p>{t("library.loading")}</p>;
  const hours = Math.floor(usage.uptime / 3600);
  const imports = usage.storages.some((s) => s.content.includes("import"));
  const candidate = usage.storages.find((s) => FILE_STORAGES.includes(s.type));
  return (
    <>
      {error && <ErrorMessage error={error} />}
      <section className="usage" aria-label={node}>
        <Meter
          icon={Cpu}
          label={t("home.cpu")}
          percent={usage.cpu_percent}
          {...cores(usage.cpu_cores, usage.cpus)}
        />
        <Meter
          icon={MemoryStick}
          label={t("home.memory")}
          percent={(100 * usage.memory_used) / usage.memory_total}
          detail={size(usage.memory_used, usage.memory_total)}
        />
        {usage.disk_total > 0 && (
          <Meter
            icon={HardDrive}
            label={t("pve.systemDisk")}
            percent={(100 * usage.disk_used) / usage.disk_total}
            detail={size(usage.disk_used, usage.disk_total)}
          />
        )}
      </section>
      <section className="usage" aria-label={t("pve.storages")}>
        <h2 className="usage-title">{t("pve.storages")}</h2>
        {usage.storages.map((s) => (
          <Meter
            key={s.name}
            icon={Database}
            label={s.name}
            percent={s.total ? (100 * s.used) / s.total : 0}
            detail={size(s.used, s.total)}
          />
        ))}
      </section>
      <table className="facts">
        <tbody>
          <tr>
            <td>{t("pve.version")}</td>
            <td>
              {t(isEsxiId(server.id) ? "esxi.versionValue" : "pve.versionValue", {
                version: usage.version,
              })}
            </td>
          </tr>
          <tr>
            <td>{t("pve.cpuModel")}</td>
            <td>{usage.cpu_model}</td>
          </tr>
          <tr>
            <td>{t("pve.uptime")}</td>
            <td>
              {t("pve.uptimeValue", {
                days: Math.floor(hours / 24),
                hours: hours % 24,
                minutes: Math.floor(usage.uptime / 60) % 60,
              })}
            </td>
          </tr>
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
        </tbody>
      </table>
    </>
  );
}

function Tasks({ server, node }: PanelProps) {
  const { t, i18n } = useTranslation();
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
            <td>{task.kind}</td>
            <td>{task.target}</td>
            <td>{task.user}</td>
            <td>{task.ended === null ? t("pve.taskRunning") : task.status}</td>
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
  const [nodes, setNodes] = useState<string[]>([]);
  const [chosen, setChosen] = useState("");
  const [panel, setPanel] = useState<Panel>("summary");
  // Kept once opened: leaving the tab must not end what runs in the shell.
  const [shell, setShell] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [confirming, setConfirming] = useState<"reboot" | "shutdown" | null>(null);
  const id = server?.connected ? server.id : null;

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
  }, [id]);

  if (!server || !pve) return <div className="vm-tab-note">{t("pve.serverGone")}</div>;
  if (!server.connected) {
    return (
      <div className="vm-summary">
        <h1 className="vm-summary-name">{server.host}</h1>
        <p className="vm-summary-state">{t("pve.disconnected")}</p>
        <button type="button" className="button" onClick={() => pve.connect(server)}>
          {t("pve.connectAgain")}
        </button>
      </div>
    );
  }
  const node = nodes.includes(chosen) ? chosen : (nodes[0] ?? "");
  const shown = { server, node };
  const esxi = isEsxiId(server.id);
  return (
    <div className="server-tab">
      <div className="server-head">
        <h1>{server.host}</h1>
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
          <button type="button" className="button" onClick={() => pve.create(server)}>
            {t("menu.newVm")}
          </button>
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
        </div>
      </div>
      <div className="settings-tabs" role="tablist">
        {(esxi ? ESXI_PANELS : PANELS).map((p) => (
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
      {node && (
        <>
          {panel !== "shell" && (
            <div className="server-body" key={node}>
              {panel === "summary" && <Summary {...shown} active={active} />}
              {panel === "networks" &&
                (esxi ? <EsxiNetworks server={server} /> : <NetworksPanel {...shown} />)}
              {panel === "images" && <ImagesPanel {...shown} />}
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
