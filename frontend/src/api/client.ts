import type { components } from "./schema";
import type { FileKind } from "../platform/hostClipboard";
import { getToken } from "./token";

export type AppInfo = components["schemas"]["AppInfo"];
export type AuthMe = components["schemas"]["Me"];
export type HostUsage = components["schemas"]["HostUsage"];
export type HostSummary = components["schemas"]["HostSummary"];
export type SharingState = components["schemas"]["SharingState"];
export type DiskSize = components["schemas"]["DiskSize"];
export type DiskCreate = components["schemas"]["DiskCreate"];
export type VmSummary = components["schemas"]["VmSummary"];
export type VmState = VmSummary["state"];
export type DeletionPlan = components["schemas"]["DeletionPlan"];
export type DeletionResult = components["schemas"]["DeletionResult"];
export type KeepReason = components["schemas"]["KeptFile"]["reason"];
export type PowerAction =
  "start" | "shutdown" | "reboot" | "reset" | "poweroff" | "pause" | "resume";
export type LibraryInfo = components["schemas"]["LibraryInfo"];
export type FolderDeletionPlan = components["schemas"]["FolderDeletionPlan"];
export type FolderMovePlan = components["schemas"]["FolderMovePlan"];
export type ImportResult = components["schemas"]["ImportResult"];
export type TidyPlan = components["schemas"]["TidyPlan"];
export type FileListing = components["schemas"]["FileListing"];
export type FoundVm = components["schemas"]["FoundVm"];
export type ScanChoice = components["schemas"]["ScanChoice"];
export type ScanResult = components["schemas"]["ScanResult"];
export type Drift = VmSummary["drift"][number];
export type Network = components["schemas"]["Network"];
export type EsxiConnect = components["schemas"]["EsxiConnect"];
export type EsxiNetwork = components["schemas"]["EsxiNetwork"];
export type EsxiNetworkCreate = components["schemas"]["EsxiNetworkCreate"];
/** A VM that moves while it runs, and with its snapshots. */
type How = Partial<Pick<components["schemas"]["DownloadRequest"], "live" | "snapshots">>;
export type PveBackup = components["schemas"]["PveBackup"];
export type PveBackupJob = components["schemas"]["PveBackupJob"];
export type PveBackupJobCreate = components["schemas"]["PveBackupJobCreate"];
export type PveBackups = components["schemas"]["PveBackups"];
export type ManagerConnect = components["schemas"]["ManagerConnect"];
export type PveTransfer = components["schemas"]["TransferRequest"];
export type PeerInfo = components["schemas"]["PeerInfo"];
export type AccountChange = Pick<SharingAccount, "role"> &
  Partial<Pick<SharingAccount, "vms">> & { password?: string };
export type SharingAccount = components["schemas"]["SharingAccount"];
export type PeerConnect = components["schemas"]["PeerConnect"];
export type HostCard = components["schemas"]["HostCard"];
// Fields with a default on the server stay optional here.
type Defaulted<T> = Omit<T, "gateway" | "vlans"> &
  Partial<Pick<T & { gateway: unknown; vlans: unknown }, "gateway" | "vlans">>;
export type NetworkSettings = Defaulted<components["schemas"]["NetworkSettings"]>;
export type NetworkCreate = Defaulted<components["schemas"]["NetworkCreate"]>;
export type NetworkSuggestion = components["schemas"]["Suggestion"];
export type NetworkExport = components["schemas"]["NetworkExport"];
export type NetworkImport = components["schemas"]["NetworkExport"];
export type ImportReport = components["schemas"]["ImportReport"];
export type Config = Required<components["schemas"]["Config"]>;
export type DisplayInfo = components["schemas"]["DisplayInfo"];
export type IsoListing = components["schemas"]["IsoListing"];
export type IsoFile = components["schemas"]["IsoFile"];
export type AccessReport = components["schemas"]["AccessReport"];
export type CdromDevice = components["schemas"]["CdromDevice"];
export type UsbDevice = components["schemas"]["UsbDevice"];
export type ProfileInfo = components["schemas"]["ProfileInfo"];
export type HostCapabilities = components["schemas"]["HostInfo"];
export type NewVmRequest = components["schemas"]["NewVmRequest"];
export type EasyInstall = components["schemas"]["EasyInstall"];
export type EasyMedia = components["schemas"]["Media"];
export type Hardware = components["schemas"]["Hardware"];
export type Drive = components["schemas"]["Drive"];
export type HardwareNic = components["schemas"]["Nic"];
export type NicChange = components["schemas"]["NicChange"];
export type VmOptions = components["schemas"]["Options"];
export type VmOptionsChange = components["schemas"]["OptionsChange"];
export type BootDevice = components["schemas"]["BootDevice"];
export type Reservation = Required<components["schemas"]["Reservation"]>;
export type Finding = components["schemas"]["Finding"];
export type LabMap = components["schemas"]["LabMap"];
export type LabMapVm = components["schemas"]["MapVm"];
export type LabMapNic = components["schemas"]["MapNic"];
export type LabFinding = components["schemas"]["LabFinding"];
export type LabFile = components["schemas"]["LabFile"];
export type LabPlan = components["schemas"]["LabPlan"];
export type LabImport = components["schemas"]["LabImport"];
export type LabCatalogue = components["schemas"]["Catalogue"];
export type SharedLab = components["schemas"]["CatalogueLab"];
export type LabVm = components["schemas"]["LabVm"];
/** Where a VM copied from or to another KVM Studio goes. */
export type CopyPlace = Omit<components["schemas"]["PeerDownload"], "uuid">;
export type GuestSession = components["schemas"]["GuestSession"];
export type VmBackups = components["schemas"]["VmBackups"];
export type BackupSettings = Required<components["schemas"]["BackupSettings"]>;
export type PortForward = components["schemas"]["PortForward"];
export type Snapshot = components["schemas"]["Snapshot"];
export type LostSnapshot = components["schemas"]["LostSnapshot"];
export type AutoSnapshots = components["schemas"]["AutoSnapshotsChoice"];
export type SnapshotLimits = components["schemas"]["SnapshotLimits"];
export type RunningVm = components["schemas"]["RunningVm"];
export type CloseResult = components["schemas"]["ActionResult"];
export type IsoLibrary = components["schemas"]["IsoLibrary"];
export type Preferences = components["schemas"]["Preferences"] & { config: Config };
export type SaveResult = components["schemas"]["SaveResult"];
export type NewIsoLibrary = components["schemas"]["NewIsoLibrary"];
export type IsoLibraryChange = components["schemas"]["IsoLibraryChange"] & { config: Config };
export type GuestToolsInfo = components["schemas"]["GuestToolsInfo"];
/** The account ESXi asks for, of the system inside the VM. */
type GuestAccountBody = components["schemas"]["GuestAccount"];
export type GuestFamily = components["schemas"]["InsertRequest"]["family"];
export type InsertResult = components["schemas"]["InsertResult"];
export type SetupStatus = components["schemas"]["SetupStatus"];
export type GroupState = SetupStatus["libvirt_group"];
export type UninstallPlan = components["schemas"]["UninstallPlan"];
export type UninstallRequest = components["schemas"]["UninstallRequest"];
export type UninstallReport = components["schemas"]["UninstallReport"];
export type CloneRequest = components["schemas"]["CloneRequest"];
export type ActivityEntry = components["schemas"]["ActivityEntry"];
export type ImportPlan = components["schemas"]["ImportPlan"];
export type ImportRequest = components["schemas"]["ImportRequest"];
export type CutCopy = components["schemas"]["CutCopy"];
export type CopyFacts = components["schemas"]["CopyFacts"];
export type TaskInfo = components["schemas"]["TaskInfo"];
export type PciGroup = components["schemas"]["PciGroup"];
export type Passthrough = components["schemas"]["Passthrough"];
export type SharedFolder = components["schemas"]["SharedFolder"];
export type ExportFormat = NonNullable<components["schemas"]["ExportRequest"]["format"]>;
export type PveAccess = components["schemas"]["PveAccess"];
export type PvePermission = components["schemas"]["PvePermission"];
export type PveCloneRequest = components["schemas"]["PveCloneRequest"];
export type PveServer = components["schemas"]["PveServer"];
export type PveVm = components["schemas"]["PveVm"];
export type PveVmDetails = components["schemas"]["PveVmDetails"];
export type PveMigration = components["schemas"]["PveMigration"];
export type PveNode = components["schemas"]["PveNode"];
export type PveConnect = components["schemas"]["ConnectRequest"];
export type PveCreate = components["schemas"]["CreateRequest"];
export type PvePower = components["schemas"]["PowerRequest"]["action"];
export type PveUsage = components["schemas"]["PveUsage"];
export type PveImage = components["schemas"]["PveImage"];
export type PveVolume = components["schemas"]["PveVolume"];
export type PveNetwork = components["schemas"]["PveNetwork"];
export type PveLogRow = components["schemas"]["PveLogRow"];
export type PveNetworks = components["schemas"]["PveNetworks"];
export type PveNetworkChange = components["schemas"]["PveNetworkChange"];
export type PveTask = components["schemas"]["PveTask"];
export type PveHardware = components["schemas"]["PveHardware"];
export type PveDrive = components["schemas"]["PveDrive"];
export type PveNic = components["schemas"]["PveNic"];
export type PveNicChange = components["schemas"]["PveNicChange"];
export type PveOptionsChange = components["schemas"]["PveOptionsChange"];
export type PveDiskCreate = components["schemas"]["PveDiskCreate"];
export type PveSnapshot = components["schemas"]["PveSnapshot"];
export type Diagnostics = components["schemas"]["Diagnostics"];
export type DiagnosticFinding = components["schemas"]["DiagnosticFinding"];
export type UpdateState = components["schemas"]["UpdateState"];
export type Tutorials = components["schemas"]["Tutorials"];
export type Script = components["schemas"]["Script"];
export type ScriptContent = components["schemas"]["ScriptContent"];
export type ScriptVm = components["schemas"]["ScriptVm"];
export type ScriptVms = components["schemas"]["ScriptVms"];
export type ScriptRun = components["schemas"]["ScriptRun"];
export type PluginInfo = components["schemas"]["PluginInfo"];
export type PluginPlace = Partial<components["schemas"]["PluginPlace"]>;
export type PluginList = components["schemas"]["PluginList"];
export type PluginConnect = components["schemas"]["PluginConnect"];
export type PackageState = components["schemas"]["PackageState"];
type ApiErrorBody = components["schemas"]["ApiError"];

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;

  constructor(status: number, code: string, detail: string) {
    super(detail);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    typeof (value as ApiErrorBody).error?.code === "string"
  );
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const raw = body instanceof Blob;
  if (raw) headers["Content-Type"] = "application/octet-stream";
  else if (body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: raw ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new ApiError(0, "network.unreachable", String(err));
  }

  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (isErrorBody(data)) {
      throw new ApiError(response.status, data.error.code, data.error.detail);
    }
    throw new ApiError(response.status, "http.error", `HTTP ${response.status}`);
  }
  return data as T;
}

/** The VMs and tasks of another KVM Studio: "kvm:<peer>:<id there>". */
const PEER_ID = /^kvm:([0-9a-f]+):(.*)$/;
export const peerScope = (peer: string) => `kvm:${peer}:`;
export const isPeerId = (id: string) => PEER_ID.test(id);
/** The tab of the other computer itself: its scope, without a VM. */
export const isPeerTab = (id: string) => PEER_ID.exec(id)?.[2] === "";

/** Where to ask: this computer, or the KVM Studio an id belongs to. */
function rootOf(id?: string): { root: string; rest: string } {
  const peer = id === undefined ? null : PEER_ID.exec(id);
  return peer
    ? { root: `/api/peers/${peer[1]}/api`, rest: peer[2] ?? "" }
    : { root: "/api", rest: id ?? "" };
}
const scoped = (path: string, scope?: string) => `${rootOf(scope).root}${path}`;
export function vmPath(uuid: string): string {
  const { root, rest } = rootOf(uuid);
  return `${root}/vms/${encodeURIComponent(rest)}`;
}
/** What a peer calls "id" is only known there: its scope goes with it. */
const prefixOf = (scope?: string) => PEER_ID.exec(scope ?? "")?.[1];
const withScope = (id: string, scope?: string) => {
  const peer = prefixOf(scope);
  return peer === undefined ? id : peerScope(peer) + id;
};
const task = (work: Promise<TaskInfo>, scope: string) =>
  work.then((info) => {
    const { vm } = info.result;
    const result =
      typeof vm === "string" ? { ...info.result, vm: withScope(vm, scope) } : info.result;
    return { ...info, id: withScope(info.id, scope), result };
  });
const taskPath = (id: string) => {
  const { root, rest } = rootOf(id);
  return `${root}/tasks/${encodeURIComponent(rest)}`;
};
const peerPath = (peer: string) => `/api/peers/${encodeURIComponent(peer)}`;
/** An ESXi server, by its id: it answers with the same shapes at another address. */
export const isEsxiId = (server: string) => server.startsWith("esxi-");
/** The server of a plugin: "plug-<plugin>-<number>". */
const PLUGIN_ID = /^plug-([a-z0-9_]+)-[0-9a-f]+$/;
export const isPluginId = (server: string) => PLUGIN_ID.test(server);
export const pluginOf = (server: string) => PLUGIN_ID.exec(server)?.[1] ?? "";
/** A Datacenter Manager, or one of the servers it knows: "pdm-<number>.<name>". */
export const isManagedId = (server: string) => server.startsWith("pdm-");
const PLUGINS = "/api/plugins/servers";
const PVE = "/api/pve/servers";
const ESXI = "/api/esxi/servers";
const pvePath = (server: string) =>
  `${isPluginId(server) ? PLUGINS : isEsxiId(server) ? ESXI : PVE}/${encodeURIComponent(server)}`;
const onNode = (node: string) => `?node=${encodeURIComponent(node)}`;
/** Where the console and the shell of a server are opened with the key it gave. */
export const pveSocketPath = (server: string, key: string) =>
  `${pvePath(server)}/console?key=${encodeURIComponent(key)}`;
const pveNodePath = (server: string, node: string) =>
  `${pvePath(server)}/nodes/${encodeURIComponent(node)}`;
export const pveVmPath = (server: string, vmid: number) => `${pvePath(server)}/vms/${vmid}`;

export const api = {
  info: () => request<AppInfo>("GET", "/api/info"),
  me: () => request<AuthMe>("GET", "/api/auth/me"),
  login: (user: string, password: string) =>
    request<undefined>("POST", "/api/auth/login", { user, password }),
  logout: () => request<undefined>("POST", "/api/auth/logout"),
  sharing: () => request<SharingState>("GET", "/api/sharing"),
  guestSessions: () => request<GuestSession[]>("GET", "/api/sharing/sessions"),
  closeGuestSession: (id: string) =>
    request<undefined>("DELETE", `/api/sharing/sessions/${encodeURIComponent(id)}`),
  /** Makes the account, or changes it: without a password it keeps its own. */
  putAccount: (name: string, change: AccountChange) =>
    request<undefined>("PUT", `/api/sharing/accounts/${encodeURIComponent(name)}`, change),
  deleteAccount: (name: string) =>
    request<undefined>("DELETE", `/api/sharing/accounts/${encodeURIComponent(name)}`),
  listVms: (scope?: string) =>
    request<VmSummary[]>("GET", scoped("/vms", scope)).then((vms) =>
      prefixOf(scope) === undefined
        ? vms
        : vms.map((vm) => ({ ...vm, uuid: withScope(vm.uuid, scope) })),
    ),
  peers: () => request<PeerInfo[]>("GET", "/api/peers"),
  connectPeer: (body: PeerConnect) => request<PeerInfo>("POST", "/api/peers", body),
  renamePeer: (peer: string, name: string) => request<undefined>("PATCH", peerPath(peer), { name }),
  disconnectPeer: (peer: string) => request<undefined>("POST", `${peerPath(peer)}/disconnect`),
  /** The VM keeps its scoped id here: only the part the peer knows is sent. */
  peerDownload: (peer: string, uuid: string, body: CopyPlace) =>
    request<TaskInfo>("POST", `${peerPath(peer)}/download`, { ...body, uuid: rootOf(uuid).rest }),
  peerUpload: (peer: string, uuid: string, body: CopyPlace) =>
    request<TaskInfo>("POST", `${peerPath(peer)}/upload`, { ...body, uuid }),
  keyring: () => request<{ available: boolean }>("GET", "/api/keyring"),
  forgetPeer: (peer: string) => request<undefined>("DELETE", peerPath(peer)),
  /** force: start a VM even though linked clones depend on its disks. */
  power: (uuid: string, action: PowerAction, force = false) =>
    request<undefined>("POST", `${vmPath(uuid)}/power/${action}${force ? "?force=true" : ""}`),
  cloneVm: (uuid: string, body: CloneRequest) =>
    task(request<TaskInfo>("POST", `${vmPath(uuid)}/clone`, body), uuid),
  setTemplate: (uuid: string, template: boolean) =>
    request<undefined>("PUT", `${vmPath(uuid)}/template`, { template }),
  exportVm: (uuid: string, folder: string, name: string, format: ExportFormat) =>
    request<TaskInfo>("POST", `${vmPath(uuid)}/export`, { folder, name, format }),
  linkedClones: (uuid: string) =>
    request<{ names: string[] }>("GET", `${vmPath(uuid)}/linked-clones`),
  task: (id: string) => task(request<TaskInfo>("GET", taskPath(id)), id),
  /** Every operation of this computer under way. */
  tasks: () => request<TaskInfo[]>("GET", "/api/tasks"),
  activity: () => request<ActivityEntry[]>("GET", "/api/activity"),
  /** Before a copy or an export. Another computer only says what its settings tell. */
  copyFacts: async (uuid: string, folder?: string): Promise<CopyFacts> => {
    if (prefixOf(uuid)) return { tpm: (await api.options(uuid)).tpm, needed: 0, free: null };
    const into = folder ? `&folder=${encodeURIComponent(folder)}` : "";
    return request("GET", `/api/copies/facts?vm=${uuid}${into}`);
  },
  pveCopyFacts: (server: string, vmid: number) =>
    request<CopyFacts>("GET", `/api/copies/facts?server=${server}&vmid=${vmid}`),
  cutCopies: () => request<CutCopy[]>("GET", "/api/copies/unfinished"),
  resumeCopy: (copy: CutCopy) =>
    request<TaskInfo>("POST", `${copy.path}?resume=${copy.id}`, copy.body),
  giveUpCopy: (id: string) => request<undefined>("DELETE", `/api/copies/unfinished/${id}`),
  cancelTask: (id: string) => task(request<TaskInfo>("POST", `${taskPath(id)}/cancel`), id),
  rename: (uuid: string, name: string) => request<undefined>("PATCH", vmPath(uuid), { name }),
  setNotes: (uuid: string, notes: string) =>
    request<undefined>("PUT", `${vmPath(uuid)}/notes`, { notes }),
  deletionPlan: (uuid: string) => request<DeletionPlan>("GET", `${vmPath(uuid)}/deletion-plan`),
  deleteVm: (uuid: string, files: boolean) =>
    request<DeletionResult>("DELETE", `${vmPath(uuid)}?files=${files}`),
  moveVm: (uuid: string, folder: string) =>
    request<undefined>("POST", `${vmPath(uuid)}/move`, { folder }),
  importVm: (uuid: string, folder: string) =>
    request<ImportResult>("POST", `${vmPath(uuid)}/import`, { folder }),
  tidyPlan: (uuid: string) => request<TidyPlan>("GET", `${vmPath(uuid)}/tidy`),
  tidyVm: (uuid: string) => request<TidyPlan>("POST", `${vmPath(uuid)}/tidy`),
  scan: (path: string) => request<FoundVm[]>("GET", `/api/scan?path=${encodeURIComponent(path)}`),
  scanPlan: (path: string, choices: ScanChoice[]) =>
    request<{ moves: [string, string][] }>("POST", "/api/scan/plan", { path, choices }),
  scanImport: (path: string, choices: ScanChoice[]) =>
    request<ScanResult>("POST", "/api/scan/import", { path, choices }),
  sendFile: (uuid: string, body: { paths: string[]; folder: string; replace: boolean }) =>
    request<TaskInfo>("POST", `${vmPath(uuid)}/files/send`, body),
  fetchFile: (uuid: string, body: { paths: string[]; folder: string }) =>
    request<TaskInfo>("POST", `${vmPath(uuid)}/files/fetch`, body),
  listFiles: (path: string | null, kind: FileKind | "folder") =>
    request<FileListing>(
      "GET",
      `/api/files?kind=${kind}${path ? `&path=${encodeURIComponent(path)}` : ""}`,
    ),
  library: (scope?: string) => request<LibraryInfo>("GET", scoped("/library", scope)),
  createFolder: (path: string) =>
    request<{ path: string }>("POST", "/api/library/folders", { path }),
  openFolder: (path: string) => request<undefined>("POST", "/api/library/folders/open", { path }),
  renameFolder: (path: string, name: string) =>
    request<{ path: string }>("POST", "/api/library/folders/rename", { path, name }),
  folderMovePlan: (path: string, parent: string) =>
    request<FolderMovePlan>(
      "GET",
      `/api/library/folders/move-plan?path=${encodeURIComponent(path)}&parent=${encodeURIComponent(parent)}`,
    ),
  moveFolder: (path: string, parent: string, before: string | null) =>
    request<{ path: string }>("POST", "/api/library/folders/move", { path, parent, before }),
  setFolderOrder: (parent: string, names: string[]) =>
    request<undefined>("PUT", "/api/library/order", { parent, names }),
  folderDeletionPlan: (path: string) =>
    request<FolderDeletionPlan>(
      "GET",
      `/api/library/folders/deletion-plan?path=${encodeURIComponent(path)}`,
    ),
  importPlan: (path: string) => request<ImportPlan>("POST", "/api/import/plan", { path }),
  importAppliance: (body: ImportRequest) => request<TaskInfo>("POST", "/api/import", body),
  profiles: (scope?: string) => request<ProfileInfo[]>("GET", scoped("/profiles", scope)),
  guessProfile: (iso: string, scope?: string) =>
    request<{ profile: string }>(
      "GET",
      scoped(`/profiles/guess?iso=${encodeURIComponent(iso)}`, scope),
    ),
  hostUsage: () => request<HostUsage>("GET", "/api/host/usage"),
  /** Of another computer too, with the rights of a guest there. */
  hostSummary: (scope?: string) => request<HostSummary>("GET", scoped("/host/summary", scope)),
  host: (scope?: string) => request<HostCapabilities>("GET", scoped("/host", scope)),
  createVm: (body: NewVmRequest, scope?: string) =>
    request<{ uuid: string }>("POST", scoped("/vms", scope), body).then(({ uuid }) => ({
      uuid: withScope(uuid, scope),
    })),
  easyMedia: (iso: string) =>
    request<EasyMedia>("GET", `/api/easy-install/media?iso=${encodeURIComponent(iso)}`),
  easyRegions: () => request<string[]>("GET", "/api/easy-install/regions"),
  easyInstall: (body: EasyInstall) => request<{ uuid: string }>("POST", "/api/easy-install", body),
  hardware: (uuid: string) => request<Hardware>("GET", `${vmPath(uuid)}/hardware`),
  snapshots: (uuid: string) => request<Snapshot[]>("GET", `${vmPath(uuid)}/snapshots`),
  snapshotLimits: (uuid: string) =>
    request<SnapshotLimits>("GET", `${vmPath(uuid)}/snapshots/limits`),
  takeSnapshot: (uuid: string, name: string, description: string, memory: boolean) =>
    task(
      request<TaskInfo>("POST", `${vmPath(uuid)}/snapshots`, { name, description, memory }),
      uuid,
    ),
  describeSnapshot: (uuid: string, name: string, label: string, description: string) =>
    request<undefined>("PATCH", `${vmPath(uuid)}/snapshots/${encodeURIComponent(name)}`, {
      label,
      description,
    }),
  lostSnapshots: (uuid: string) => request<LostSnapshot[]>("GET", `${vmPath(uuid)}/lost-snapshots`),
  deleteLostSnapshot: (uuid: string, name: string) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/lost-snapshots?name=${encodeURIComponent(name)}`),
  autoSnapshots: (uuid: string) => request<AutoSnapshots>("GET", `${vmPath(uuid)}/auto-snapshots`),
  setAutoSnapshots: (uuid: string, body: AutoSnapshots) =>
    request<undefined>("PUT", `${vmPath(uuid)}/auto-snapshots`, body),
  revertSnapshot: (uuid: string, name: string) =>
    request<undefined>("POST", `${vmPath(uuid)}/snapshots/${encodeURIComponent(name)}/revert`),
  deleteSnapshot: (uuid: string, name: string) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/snapshots/${encodeURIComponent(name)}`),
  options: (uuid: string) => request<VmOptions>("GET", `${vmPath(uuid)}/options`),
  setOptions: (uuid: string, change: VmOptionsChange) =>
    request<{ restart_required: boolean }>("PUT", `${vmPath(uuid)}/options`, change),
  setCpuMemory: (uuid: string, memory_mib: number, cpu: { vcpus: number; threads: number }) =>
    request<{ restart_required: boolean }>("PUT", `${vmPath(uuid)}/hardware/cpu-memory`, {
      memory_mib,
      ...cpu,
    }),
  addNic: (uuid: string, network: string, model: string) =>
    request<HardwareNic>("POST", `${vmPath(uuid)}/nics`, { network, model }),
  changeNic: (uuid: string, mac: string, change: NicChange) =>
    request<{ restart_required: boolean }>(
      "PATCH",
      `${vmPath(uuid)}/nics/${encodeURIComponent(mac)}`,
      change,
    ),
  newMac: (uuid: string, mac: string) =>
    request<{ mac: string }>("POST", `${vmPath(uuid)}/nics/${encodeURIComponent(mac)}/new-mac`),
  removeNic: (uuid: string, mac: string) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/nics/${encodeURIComponent(mac)}`),
  addCdrom: (uuid: string, path: string | null) =>
    request<{ restart_required: boolean }>("POST", `${vmPath(uuid)}/cdroms`, { path }),
  removeCdrom: (uuid: string, target: string) =>
    request<{ restart_required: boolean }>(
      "DELETE",
      `${vmPath(uuid)}/cdroms/${encodeURIComponent(target)}`,
    ),
  isos: (scope?: string) => request<IsoListing>("GET", scoped("/isos", scope)),
  isoAccess: (path: string, scope?: string) =>
    request<AccessReport>("GET", scoped(`/isos/access?path=${encodeURIComponent(path)}`, scope)),
  fixIsoAccess: (path: string) => request<AccessReport>("POST", "/api/isos/access/fix", { path }),
  cdroms: (uuid: string) => request<CdromDevice[]>("GET", `${vmPath(uuid)}/cdroms`),
  usbDevices: () => request<UsbDevice[]>("GET", "/api/usb"),
  connectUsb: (uuid: string, bus: number, device: number) =>
    request<UsbDevice>("POST", `${vmPath(uuid)}/usb`, { bus, device }),
  disconnectUsb: (uuid: string, bus: number, device: number) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/usb/${bus}/${device}`),
  passthrough: (uuid: string) => request<Passthrough>("GET", `${vmPath(uuid)}/passthrough`),
  pciGroups: () => request<PciGroup[]>("GET", "/api/pci"),
  addPci: (uuid: string, group: number) =>
    request<undefined>("POST", `${vmPath(uuid)}/passthrough/pci`, { group }),
  removePci: (uuid: string, address: string) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/passthrough/pci/${encodeURIComponent(address)}`),
  shareFolder: (uuid: string, folder: { name: string; path: string; read_only: boolean }) =>
    request<SharedFolder>("POST", `${vmPath(uuid)}/passthrough/folders`, folder),
  unshareFolder: (uuid: string, name: string) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/passthrough/folders/${encodeURIComponent(name)}`),
  changeMedia: (uuid: string, target: string, path: string | null) =>
    request<undefined>("PUT", `${vmPath(uuid)}/cdroms/${encodeURIComponent(target)}`, { path }),
  diskSize: (uuid: string, target: string) =>
    request<DiskSize>("GET", `${vmPath(uuid)}/disks/${encodeURIComponent(target)}`),
  disksFolder: (uuid: string) => request<{ path: string }>("GET", `${vmPath(uuid)}/disks-folder`),
  addDisk: (uuid: string, disk: DiskCreate) =>
    request<{ target: string; path: string }>("POST", `${vmPath(uuid)}/disks`, disk),
  removeDisk: (uuid: string, target: string, deleteFile: boolean) =>
    request<{ deleted: string[] }>(
      "DELETE",
      `${vmPath(uuid)}/disks/${encodeURIComponent(target)}?delete_file=${String(deleteFile)}`,
    ),
  expandDisk: (uuid: string, target: string, gib: number) =>
    request<DiskSize>("POST", `${vmPath(uuid)}/disks/${encodeURIComponent(target)}/expand`, {
      gib,
    }),
  display: (uuid: string) => request<DisplayInfo>("GET", `${vmPath(uuid)}/display`),
  // vm: vmPath or pveVmPath, the same routes for a VM of this computer and of a server.
  guestTools: (vm: string) => request<GuestToolsInfo>("GET", `${vm}/guest-tools`),
  insertGuestTools: (vm: string, family: GuestFamily) =>
    request<InsertResult>("POST", `${vm}/guest-tools`, { family }),
  ejectGuestTools: (vm: string) => request<{ drives: string[] }>("POST", `${vm}/guest-tools/eject`),
  agentStatus: (vm: string) => request<{ responding: boolean }>("GET", `${vm}/agent`),
  addVnc: (uuid: string) =>
    request<{ restart_required: boolean }>("POST", `${vmPath(uuid)}/display/vnc`),
  enableClipboard: (uuid: string) =>
    request<{ restart_required: boolean }>("POST", `${vmPath(uuid)}/display/clipboard`),
  runningVms: () => request<RunningVm[]>("GET", "/api/session/running"),
  closeAction: (action: "suspend" | "shutdown" | "poweroff") =>
    request<CloseResult>("POST", `/api/session/running/${action}`),
  restart: () => request<{ restarting: boolean }>("POST", "/api/restart"),
  preferences: () => request<Preferences>("GET", "/api/preferences"),
  savePreferences: (config: Config) => request<SaveResult>("PUT", "/api/preferences", config),
  addIsoLibrary: (library: NewIsoLibrary) =>
    request<IsoLibraryChange>("POST", "/api/preferences/iso-libraries", library),
  removeIsoLibrary: (path: string) =>
    request<IsoLibraryChange>("POST", "/api/preferences/iso-libraries/remove", { path }),
  /** Of both kinds. */
  /** The folder of each server that has one, by server id. */
  serverFolders: () => request<Record<string, string>>("GET", "/api/server-folders"),
  fileServers: (servers: string[], folder: string) =>
    request<Record<string, string>>("PUT", "/api/server-folders", { servers, folder }),
  /** The rows of the library that are folded up. */
  closedNodes: () => request<string[]>("GET", "/api/server-folders/closed"),
  closeNodes: (nodes: string[]) =>
    request<undefined>("PUT", "/api/server-folders/closed", { nodes }),
  /** The servers in the order they were given by hand; the others come after. */
  serverOrder: () => request<string[]>("GET", "/api/server-folders/order"),
  orderServers: (servers: string[]) =>
    request<undefined>("PUT", "/api/server-folders/order", { servers }),
  pveServers: async () =>
    (await Promise.all([PVE, ESXI, PLUGINS].map((at) => request<PveServer[]>("GET", at)))).flat(),
  pveConnect: (body: PveConnect) => request<PveServer>("POST", PVE, body),
  pdmConnect: (body: ManagerConnect) => request<PveServer>("POST", "/api/pve/managers", body),
  pveMigrateElsewhere: (
    server: string,
    vmid: number,
    body: { server: string; storage: string; bridge: string; keep: boolean },
  ) => request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/remote-migrate`, body),
  esxiConnect: (body: EsxiConnect) => request<PveServer>("POST", ESXI, body),
  pluginConnect: (body: PluginConnect) => request<PveServer>("POST", PLUGINS, body),
  plugins: () => request<PluginList>("GET", "/api/plugins"),
  addPlugin: (archive: Blob) => request<PluginInfo>("POST", "/api/plugins", archive),
  allowPlugin: (id: string, digest: string) =>
    request<PluginInfo>("POST", `/api/plugins/${id}/allow`, { digest }),
  refusePlugin: (id: string) => request<undefined>("POST", `/api/plugins/${id}/refuse`),
  removePlugin: (id: string) => request<undefined>("DELETE", `/api/plugins/${id}`),
  pluginAction: (id: string, action: number, uuid: string) =>
    request<TaskInfo>("POST", `/api/plugins/${id}/actions/${action}`, { uuid }),
  pluginServerAction: (
    id: string,
    action: number,
    body: { server: string; vmid: number | null; unreachable: boolean },
  ) => request<TaskInfo>("POST", `/api/plugins/${id}/server-actions/${action}`, body),
  openPluginWindow: (id: string, number: number, place: PluginPlace) =>
    request<{ path: string }>("POST", `/api/plugins/${id}/windows/${number}`, place),
  askPlugin: (id: string, number: number, place: PluginPlace, data: unknown) =>
    request<{ answer: unknown }>("POST", `/api/plugins/${id}/windows/${number}/ask`, {
      place,
      data,
    }),
  esxiNetworks: (server: string, node: string) =>
    request<EsxiNetwork[]>("GET", `${pvePath(server)}/networks${onNode(node)}`),
  esxiCreateNetwork: (server: string, node: string, body: EsxiNetworkCreate) =>
    request<undefined>("POST", `${pvePath(server)}/networks${onNode(node)}`, body),
  esxiChangeNetwork: (server: string, node: string, name: string, vlan: number) =>
    request<undefined>(
      "PUT",
      `${pvePath(server)}/networks/${encodeURIComponent(name)}${onNode(node)}`,
      { vlan },
    ),
  esxiDeleteNetwork: (server: string, node: string, name: string) =>
    request<undefined>(
      "DELETE",
      `${pvePath(server)}/networks/${encodeURIComponent(name)}${onNode(node)}`,
    ),
  pveAccess: (server: string) => request<PveAccess>("GET", `${pvePath(server)}/access`),
  pveCreatePool: (server: string, id: string, comment: string) =>
    request<undefined>("POST", `${pvePath(server)}/access/pools`, { id, comment }),
  pveDeletePool: (server: string, pool: string) =>
    request<undefined>(
      "DELETE",
      `${pvePath(server)}/access/pools?pool=${encodeURIComponent(pool)}`,
    ),
  pveSetMember: (server: string, pool: string, vmid: number, member: boolean) =>
    request<undefined>("PUT", `${pvePath(server)}/access/pools`, { pool, vmid, member }),
  pveCreateUser: (server: string, name: string, password: string, comment: string) =>
    request<undefined>("POST", `${pvePath(server)}/access/users`, { name, password, comment }),
  pveEnableUser: (server: string, user: string, enabled: boolean) =>
    request<undefined>("PUT", `${pvePath(server)}/access/users/${encodeURIComponent(user)}`, {
      enabled,
    }),
  pveDeleteUser: (server: string, user: string) =>
    request<undefined>("DELETE", `${pvePath(server)}/access/users/${encodeURIComponent(user)}`),
  pveSetPermission: (server: string, permission: PvePermission, given: boolean) =>
    request<undefined>("PUT", `${pvePath(server)}/access/permissions`, { ...permission, given }),
  pveDisconnect: (server: string) => request<undefined>("POST", `${pvePath(server)}/disconnect`),
  pveRename: (server: string, name: string) =>
    request<undefined>("PATCH", pvePath(server), { name }),
  pveForget: (server: string) => request<undefined>("DELETE", pvePath(server)),
  pveVms: (server: string) => request<PveVm[]>("GET", `${pvePath(server)}/vms`),
  pveNodes: (server: string) => request<string[]>("GET", `${pvePath(server)}/nodes`),
  pveNode: (server: string, node: string) => request<PveNode>("GET", pveNodePath(server, node)),
  pveUsage: (server: string, node: string) =>
    request<PveUsage>("GET", `${pveNodePath(server, node)}/usage`),
  pveVolumes: (server: string, node: string, storage: string) =>
    request<PveVolume[]>(
      "GET",
      `${pveNodePath(server, node)}/storages/${encodeURIComponent(storage)}`,
    ),
  pveImages: (server: string, node: string) =>
    request<PveImage[]>("GET", `${pveNodePath(server, node)}/images`),
  pveSendImage: (
    server: string,
    node: string,
    body: { storage: string; path: string; accepted_key?: string | null },
  ) => request<TaskInfo>("POST", `${pveNodePath(server, node)}/images`, body),
  pveFetchImage: (
    server: string,
    node: string,
    body: { storage: string; url: string; name: string; sha256: string },
  ) => request<TaskInfo>("POST", `${pveNodePath(server, node)}/images/url`, body),
  pveDeleteImage: (server: string, node: string, volume: string) =>
    request<undefined>(
      "DELETE",
      `${pveNodePath(server, node)}/images?volume=${encodeURIComponent(volume)}`,
    ),
  pveAcceptImports: (server: string, storage: string) =>
    request<undefined>(
      "POST",
      `${pvePath(server)}/storages/${encodeURIComponent(storage)}/imports`,
    ),
  pveNetworks: (server: string, node: string) =>
    request<PveNetworks>("GET", `${pveNodePath(server, node)}/networks`),
  pveCreateNetwork: (server: string, node: string, name: string, body: PveNetworkChange) =>
    request<undefined>("POST", `${pveNodePath(server, node)}/networks`, { name, ...body }),
  pveChangeNetwork: (server: string, node: string, name: string, body: PveNetworkChange) =>
    request<undefined>(
      "PUT",
      `${pveNodePath(server, node)}/networks/${encodeURIComponent(name)}`,
      body,
    ),
  pveDeleteNetwork: (server: string, node: string, name: string) =>
    request<undefined>(
      "DELETE",
      `${pveNodePath(server, node)}/networks/${encodeURIComponent(name)}`,
    ),
  pveApplyNetworks: (server: string, node: string) =>
    request<undefined>("POST", `${pveNodePath(server, node)}/apply-networks`),
  pveDiscardNetworks: (server: string, node: string) =>
    request<undefined>("POST", `${pveNodePath(server, node)}/discard-networks`),
  pveTasks: (server: string, node: string) =>
    request<PveTask[]>("GET", `${pveNodePath(server, node)}/tasks`),
  pveLog: (server: string, node: string) =>
    request<PveLogRow[]>("GET", `${pveNodePath(server, node)}/log`),
  pveNodePower: (server: string, node: string, action: "reboot" | "shutdown") =>
    request<undefined>("POST", `${pveNodePath(server, node)}/power`, { action }),
  pveShell: (server: string, node: string) =>
    request<{ key: string }>("POST", `${pveNodePath(server, node)}/shell`),
  pveTerminal: (server: string, vmid: number) =>
    request<{ key: string }>("POST", `${pveVmPath(server, vmid)}/terminal`),
  pveHardware: (server: string, vmid: number) =>
    request<PveHardware>("GET", `${pveVmPath(server, vmid)}/hardware`),
  pveAddDisk: (server: string, vmid: number, body: PveDiskCreate) =>
    request<{ key: string }>("POST", `${pveVmPath(server, vmid)}/disks`, body),
  pveAttachDisk: (server: string, vmid: number, key: string, digest: string, bus: string) =>
    request<{ key: string }>("POST", `${pveVmPath(server, vmid)}/disks/${key}/attach`, {
      digest,
      bus,
    }),
  pveResizeDisk: (server: string, vmid: number, key: string, digest: string, size_gib: number) =>
    request<undefined>("PUT", `${pveVmPath(server, vmid)}/disks/${key}/size`, {
      digest,
      size_gib,
    }),
  pveRemoveDrive: (server: string, vmid: number, key: string, digest: string, erase: boolean) =>
    request<undefined>(
      "DELETE",
      `${pveVmPath(server, vmid)}/drives/${key}?digest=${digest}&erase=${erase}`,
    ),
  pveAddCdrom: (server: string, vmid: number, digest: string, volume: string | null) =>
    request<{ key: string }>("POST", `${pveVmPath(server, vmid)}/cdroms`, { digest, volume }),
  pveSetMedia: (server: string, vmid: number, key: string, digest: string, volume: string | null) =>
    request<undefined>("PUT", `${pveVmPath(server, vmid)}/cdroms/${key}`, { digest, volume }),
  pveAddNic: (server: string, vmid: number, body: PveNicChange) =>
    request<{ key: string }>("POST", `${pveVmPath(server, vmid)}/nics`, body),
  pveChangeNic: (server: string, vmid: number, key: string, body: PveNicChange) =>
    request<undefined>("PUT", `${pveVmPath(server, vmid)}/nics/${key}`, body),
  pveRemoveNic: (server: string, vmid: number, key: string, digest: string) =>
    request<undefined>("DELETE", `${pveVmPath(server, vmid)}/nics/${key}?digest=${digest}`),
  pveSendFile: (
    server: string,
    vmid: number,
    body: { paths: string[]; folder: string; replace: boolean },
  ) => request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/files/send`, body),
  esxiSendText: (server: string, vmid: number, body: GuestAccountBody & { text: string }) =>
    request<undefined>("POST", `${pveVmPath(server, vmid)}/clipboard/send`, body),
  esxiFetchText: (server: string, vmid: number, body: GuestAccountBody) =>
    request<{ text: string }>("POST", `${pveVmPath(server, vmid)}/clipboard/fetch`, body),
  pveFetchFile: (server: string, vmid: number, body: { paths: string[]; folder: string }) =>
    request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/files/fetch`, body),
  pveSnapshots: (server: string, vmid: number) =>
    request<PveSnapshot[]>("GET", `${pveVmPath(server, vmid)}/snapshots`),
  pveTakeSnapshot: (
    server: string,
    vmid: number,
    body: { name: string; description: string; memory: boolean },
  ) => request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/snapshots`, body),
  pveRevertSnapshot: (server: string, vmid: number, name: string) =>
    request<TaskInfo>(
      "POST",
      `${pveVmPath(server, vmid)}/snapshots/${encodeURIComponent(name)}/revert`,
    ),
  pveDeleteSnapshot: (server: string, vmid: number, name: string) =>
    request<TaskInfo>("DELETE", `${pveVmPath(server, vmid)}/snapshots/${encodeURIComponent(name)}`),
  pveCreate: (server: string, body: PveCreate) =>
    request<PveVm>("POST", `${pvePath(server)}/vms`, body),
  pveVm: (server: string, vmid: number) => request<PveVmDetails>("GET", pveVmPath(server, vmid)),
  pveChange: (server: string, vmid: number, body: PveOptionsChange) =>
    request<undefined>("PUT", pveVmPath(server, vmid), body),
  pveDelete: (server: string, vmid: number) =>
    request<undefined>("DELETE", pveVmPath(server, vmid)),
  pvePower: (server: string, vmid: number, action: PvePower) =>
    request<undefined>("POST", `${pveVmPath(server, vmid)}/power`, { action }),
  pveClipboard: (server: string, vmid: number) =>
    request<undefined>("POST", `${pveVmPath(server, vmid)}/clipboard`),
  pveLock: (server: string, vmid: number, locked: boolean) =>
    request<undefined>("PUT", `${pveVmPath(server, vmid)}/lock`, { locked }),
  pveTemplate: (server: string, vmid: number) =>
    request<undefined>("POST", `${pveVmPath(server, vmid)}/template`),
  pveClone: (server: string, vmid: number, body: PveCloneRequest) =>
    request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/clone`, body),
  pveMoveDisk: (
    server: string,
    vmid: number,
    key: string,
    body: { digest: string; storage: string; format: "raw" | "qcow2" | null },
  ) => request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/disks/${key}/move`, body),
  pveBackups: (server: string, node: string) =>
    request<PveBackups>("GET", `${pveNodePath(server, node)}/backups`),
  pveBackup: (
    server: string,
    vmid: number,
    body: { storage: string; mode: "snapshot" | "suspend" | "stop"; notes: string },
  ) => request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/backup`, body),
  pveRestore: (
    server: string,
    node: string,
    body: { volume: string; storage: string | null; over: number | null },
  ) => request<TaskInfo>("POST", `${pveNodePath(server, node)}/restore`, body),
  pveDeleteBackup: (server: string, node: string, volume: string) =>
    request<undefined>(
      "DELETE",
      `${pveNodePath(server, node)}/backups?volume=${encodeURIComponent(volume)}`,
    ),
  pveCreateBackupJob: (server: string, body: PveBackupJobCreate) =>
    request<undefined>("POST", `${pvePath(server)}/backup-jobs`, body),
  pveEnableBackupJob: (server: string, job: string, enabled: boolean) =>
    request<undefined>("PUT", `${pvePath(server)}/backup-jobs/${encodeURIComponent(job)}`, {
      enabled,
    }),
  pveDeleteBackupJob: (server: string, job: string) =>
    request<undefined>("DELETE", `${pvePath(server)}/backup-jobs/${encodeURIComponent(job)}`),
  pveRunBackupJob: (server: string, job: string) =>
    request<TaskInfo>("POST", `${pvePath(server)}/backup-jobs/${encodeURIComponent(job)}/run`),
  pveMigration: (server: string, vmid: number) =>
    request<PveMigration>("GET", `${pveVmPath(server, vmid)}/migration`),
  pveMigrate: (server: string, vmid: number, body: { node: string; storage: string | null }) =>
    request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/migrate`, body),
  pveConsole: (server: string, vmid: number) =>
    request<{ key: string; password: string }>("POST", `${pveVmPath(server, vmid)}/console`),
  pveDownload: (
    server: string,
    vmid: number,
    body: { name: string; folder: string; network: string | null; accepted_key?: string } & How,
  ) => request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/download`, body),
  pveTransfer: (server: string, vmid: number, body: PveTransfer) =>
    request<TaskInfo>("POST", `${pveVmPath(server, vmid)}/transfer`, body),
  pveUpload: (
    server: string,
    body: {
      uuid: string;
      node: string;
      storage: string;
      bridge: string | null;
      name: string;
      accepted_key: string | null;
    } & How,
  ) => request<TaskInfo>("POST", `${pvePath(server)}/upload`, body),
  networks: (scope?: string) => request<Network[]>("GET", scoped("/networks", scope)),
  networkSuggestion: () => request<NetworkSuggestion>("GET", "/api/networks/suggestion"),
  hostCards: () => request<HostCard[]>("GET", "/api/networks/host/cards"),
  setBridged: (name: string, card: string) =>
    request<undefined>("PUT", `/api/networks/${encodeURIComponent(name)}/bridged`, {
      interface: card,
    }),
  createNetwork: (body: NetworkCreate) => request<Network>("POST", "/api/networks", body),
  updateNetwork: (name: string, body: NetworkSettings, stopVms?: "shutdown" | "poweroff") =>
    request<undefined>("PUT", `/api/networks/${encodeURIComponent(name)}`, {
      ...body,
      stop_vms: stopVms ?? null,
    }),
  lab: (folder: string) =>
    request<LabVm[]>("GET", `/api/labs?folder=${encodeURIComponent(folder)}`),
  setLabPlaces: (vms: Pick<LabVm, "uuid" | "rank" | "pause">[]) =>
    request<undefined>("PUT", "/api/labs/places", { vms }),
  labPower: (folder: string, action: "start" | "stop") =>
    request<TaskInfo>("POST", `/api/labs/${action}`, { folder }),
  backups: (uuid: string) => request<VmBackups>("GET", `${vmPath(uuid)}/backups`),
  setBackups: (uuid: string, settings: BackupSettings) =>
    request<undefined>("PUT", `${vmPath(uuid)}/backups`, settings),
  backUp: (uuid: string) => request<TaskInfo>("POST", `${vmPath(uuid)}/backups`),
  checkBackup: (uuid: string, file: string) =>
    request<TaskInfo>("POST", `${vmPath(uuid)}/backups/check`, { file }),
  deleteBackup: (uuid: string, file: string) =>
    request<undefined>("DELETE", `${vmPath(uuid)}/backups?file=${encodeURIComponent(file)}`),
  diagnoseNetworks: (body: { host: string; port: number | null }) =>
    request<Finding[]>("POST", "/api/networks/diagnosis", body),
  labMap: (folder = "") =>
    request<LabMap>("GET", `/api/labs/map?folder=${encodeURIComponent(folder)}`),
  setLabLayout: (places: LabMap["places"]) =>
    request<undefined>("PUT", "/api/labs/layout", { places }),
  checkLab: (folder: string) =>
    request<LabFinding[]>("GET", `/api/labs/check?folder=${encodeURIComponent(folder)}`),
  exportLab: (folder: string, title: string) =>
    request<LabFile>(
      "GET",
      `/api/labs/file?folder=${encodeURIComponent(folder)}&title=${encodeURIComponent(title)}`,
    ),
  planLab: (lab: unknown) => request<LabPlan>("POST", "/api/labs/plan", lab),
  importLab: (body: LabImport) => request<TaskInfo>("POST", "/api/labs/import", body),
  labCatalogue: () => request<LabCatalogue>("GET", "/api/labs/catalogue"),
  sharedLab: (id: string) =>
    request<LabPlan>("GET", `/api/labs/catalogue/${encodeURIComponent(id)}`),
  reservations: (name: string) =>
    request<{ reservations: Reservation[] }>(
      "GET",
      `/api/networks/${encodeURIComponent(name)}/reservations`,
    ),
  setReservations: (name: string, reservations: Reservation[]) =>
    request<undefined>("PUT", `/api/networks/${encodeURIComponent(name)}/reservations`, {
      reservations,
    }),
  portForwards: (name: string) =>
    request<{ rules: PortForward[] }>("GET", `/api/networks/${encodeURIComponent(name)}/forwards`),
  setPortForwards: (name: string, rules: PortForward[]) =>
    request<{ rules: PortForward[] }>("PUT", `/api/networks/${encodeURIComponent(name)}/forwards`, {
      rules,
    }),
  portsInUse: () =>
    request<{ tcp: number[]; udp: number[] }>("GET", "/api/networks/host/ports-in-use"),
  networkPlan: (name: string, body: NetworkSettings) =>
    request<{ restart: boolean; running: string[] }>(
      "POST",
      `/api/networks/${encodeURIComponent(name)}/plan`,
      body,
    ),
  renameNetwork: (name: string, newName: string) =>
    request<undefined>("POST", `/api/networks/${encodeURIComponent(name)}/rename`, {
      name: newName,
    }),
  setNetworkState: (name: string, state: { active?: boolean; autostart?: boolean }) =>
    request<undefined>("PATCH", `/api/networks/${encodeURIComponent(name)}`, state),
  deleteNetwork: (name: string) =>
    request<undefined>("DELETE", `/api/networks/${encodeURIComponent(name)}`),
  restoreDefaultNetworks: () => request<string[]>("POST", "/api/networks/defaults"),
  setup: () => request<SetupStatus>("GET", "/api/setup"),
  joinLibvirtGroup: () =>
    request<{ libvirt_group: GroupState }>("POST", "/api/setup/libvirt-group"),
  /** Windows: a free driver, from its own site. */
  installDriver: (name: "npcap" | "usbdk") =>
    request<TaskInfo>("POST", `/api/setup/drivers/${name}`),
  createDefaultNetworks: () => request<string[]>("POST", "/api/setup/networks"),
  updateState: () => request<UpdateState>("GET", "/api/updates"),
  tutorials: () => request<Tutorials>("GET", "/api/tutorials"),
  tutorialSeen: (name: string) =>
    request<Tutorials>("PUT", `/api/tutorials/${encodeURIComponent(name)}`),
  checkUpdate: () => request<UpdateState>("POST", "/api/updates/check"),
  skipUpdate: () => request<UpdateState>("POST", "/api/updates/skip"),
  installUpdate: () => request<TaskInfo>("POST", "/api/updates/install"),
  diagnostics: () => request<Diagnostics>("GET", "/api/diagnostics"),
  /** The same, once the disks of the VMs that are off were read. */
  checkDisks: () => request<TaskInfo>("POST", "/api/diagnostics/disks"),
  scripts: () => request<Script[]>("GET", "/api/scripts"),
  scriptVms: () => request<ScriptVms>("GET", "/api/scripts/vms"),
  addScript: (script: ScriptContent) => request<Script>("POST", "/api/scripts", script),
  changeScript: (id: string, script: ScriptContent) =>
    request<Script>("PUT", `/api/scripts/${id}`, script),
  deleteScript: (id: string) => request<undefined>("DELETE", `/api/scripts/${id}`),
  runScript: (id: string, run: ScriptRun) =>
    request<TaskInfo>("POST", `/api/scripts/${id}/run`, run),
  uninstallPlan: () => request<UninstallPlan>("GET", "/api/uninstall/plan"),
  uninstall: (body: UninstallRequest) => request<UninstallReport>("POST", "/api/uninstall", body),
  removePackage: () => request<PackageState>("POST", "/api/uninstall/package"),
  packageState: () => request<PackageState>("GET", "/api/uninstall/package"),
  exportNetworks: () => request<NetworkExport>("GET", "/api/networks/export"),
  importNetworks: (body: NetworkImport) =>
    request<ImportReport>("POST", "/api/networks/import", body),
  deleteFolder: (path: string) =>
    request<{ failed: string[] }>(
      "DELETE",
      `/api/library/folders?path=${encodeURIComponent(path)}`,
    ),
};
