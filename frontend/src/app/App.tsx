import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  ApiError,
  api,
  isPeerId,
  isPeerTab,
  type UsbDevice,
  type VmSummary,
  vmPath,
} from "../api/client";
import { ErrorMessage } from "../components/ErrorMessage";
import { NotificationProvider } from "../components/Notifications";
import { useTasks } from "../components/taskContext";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { useNotifier } from "../components/notifier";
import { keepEscapeForLists } from "../components/openList";
import { TaskTrackerProvider } from "../components/TaskTracker";
import { ExportDialog } from "../features/export/ExportDialog";
import { HomeTab } from "../features/home/HomeTab";
import { LibraryActionsProvider } from "../features/library/LibraryActions";
import { refuseOtherFiles } from "../platform/hostFiles";
import { followTheme } from "../platform/titleBar";
import { LibraryPanel } from "../features/library/LibraryPanel";
import { ROOT_ID } from "../features/library/tree";
import { VmActionsProvider } from "../features/vm/VmActions";
import { NetworkEditor } from "../features/network-editor/NetworkEditor";
import { PreferencesDialog } from "../features/preferences/PreferencesDialog";
import { FirstRunWizard } from "../features/first-run/FirstRunWizard";
import { SystemCheckDialog } from "../features/first-run/SystemCheckDialog";
import { shownName } from "../features/pve/address";
import { IsoPicker } from "../features/iso-picker/IsoPicker";
import { GuestToolsDialog } from "../features/guest-tools/GuestToolsDialog";
import { VmSettings } from "../features/vm-settings/VmSettings";
import { PathPicker } from "../features/files/PathPicker";
import { GuestFilesDialog } from "../features/files/GuestFilesDialog";
import { TutorialProvider } from "../features/tutorials/TutorialProvider";
import { TutorialsDialog } from "../features/tutorials/TutorialsDialog";
import type { TutorialId } from "../features/tutorials/tutorials";
import { ToolWindows } from "./ToolWindows";
import { DESIGNER_TAB, type Tool } from "./tools";
import { DiagnosticsDialog } from "../features/diagnostics/DiagnosticsDialog";
import { UpdateDialog } from "../features/updates/UpdateDialog";
import { useUpdate } from "../features/updates/useUpdate";
import { setDiagnosticsOpener } from "../platform/diagnostics";
import { setDriverInstaller } from "../platform/drivers";
import { useDriver } from "../components/useDriver";
import { ScanDialog } from "../features/scan/ScanDialog";
import { EasyInstallDialog } from "../features/easy-install/EasyInstallDialog";
import { features } from "../platform/features";
import { NewVmWizard } from "../features/wizard/NewVmWizard";
import { FullscreenBar } from "../features/console/FullscreenBar";
import { CloseDialog } from "../features/session/CloseDialog";
import { type SnapshotKind, SnapshotRequest } from "../features/snapshots/SnapshotRequest";
import { useConsole } from "../features/console/consoleRegistry";
import { ClipboardNoticeContext } from "../features/console/clipboardNotice";
import { setConsoleMouse } from "../features/console/consoleMouse";
import { DEFAULT_HOTKEYS, HotkeysContext } from "../features/console/hotkeys";
import { useCdroms } from "../features/vm/useCdroms";
import { useUsb } from "../features/vm/useUsb";
import { type VmCommands, VmCommandsContext } from "../features/vm/vmMenu";
import {
  browserFullscreen,
  keyboardLockAvailable,
  setFullscreen,
  toggleFullscreen,
} from "../platform/fullscreen";
import {
  PveContext,
  findRemote,
  findServer,
  isRemoteTab,
  isServerTab,
  takesCopies,
} from "../features/pve/pveContext";
import { keepsSnapshots, remoteAllows, remoteMenu } from "../features/pve/pveMenu";
import { ServerTab } from "../features/pve/ServerTab";
import { PveVmTab } from "../features/pve/PveVmTab";
import { usePveServers } from "../features/pve/usePveServers";
import { PeersContext, findPeer } from "../features/peers/peersContext";
import { PeerTab } from "../features/peers/PeerTab";
import { usePeers } from "../features/peers/usePeers";
import { type PowerTarget, vmAllows } from "../features/vm/power";
import { PluginWindow } from "../features/plugins/PluginWindow";
import { useVmActions } from "../features/vm/vmActionsContext";
import { LabDesigner } from "../features/lab-designer/LabDesigner";
import { VmTab } from "../features/vm/VmTab";
import { storeGuestLanguage } from "../i18n";
import { formatSize, nameUnits } from "../i18n/units";
import { filePicker } from "../platform/folders";
import { ActivityDialog } from "../features/activity/ActivityDialog";
import { TasksDialog } from "../features/activity/TasksDialog";
import { BackupsDialog } from "../features/backups/BackupsDialog";
import { ImportDialog } from "../features/import/ImportDialog";
import { AboutDialog } from "./AboutDialog";
import { MenuBar } from "./MenuBar";
import { onlyLooks, onlySomeVms } from "../platform/viewer";
import { connectionOf } from "./connection";
import { StatusBar } from "./StatusBar";
import { HOME_TAB, TabBar } from "./TabBar";
import { Toolbar } from "./Toolbar";
import { useAppData } from "./useAppData";
import { useShortcuts } from "./useShortcuts";
import "./App.css";

export interface Layout {
  library: boolean;
  toolbar: boolean;
  statusBar: boolean;
}

/** Closing the desktop window quits; a browser tab is the user's to close. */
function desktopWindow(): boolean {
  return Boolean(window.pywebview?.api?.close_window);
}

// What a package brings with it, checked at each start.
const INSTALLATION = new Set(["programs", "helper", "networkmanager", "folder"]);
// The new version was already proposed since the start.
const PROPOSED = "kvmstudio.proposed";

export function App() {
  return (
    <NotificationProvider>
      <TaskTrackerProvider>
        <VmActionsProvider>
          <MainWindow />
        </VmActionsProvider>
      </TaskTrackerProvider>
    </NotificationProvider>
  );
}

function MainWindow() {
  const { t, i18n } = useTranslation();
  const { notify, notifyError } = useNotifier();
  const { info, vms, knownNames, library, error, loading, libvirtLost, memoryOver, refresh } =
    useAppData();
  const [layout, setLayout] = useState<Layout>({ library: true, toolbar: true, statusBar: true });
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [activityOpen, setActivityOpen] = useState(false);
  const [tasksOpen, setTasksOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const [networkEditorOpen, setNetworkEditorOpen] = useState(false);
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  const [firstRunOpen, setFirstRunOpen] = useState(false);
  const [checkOpen, setCheckOpen] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [tutorialsOpen, setTutorialsOpen] = useState(false);
  const [tutorial, setTutorial] = useState<TutorialId | null>(null);
  const tutorialShown = useCallback(() => setTutorial(null), []);
  const [tool, setTool] = useState<Tool | null>(null);
  const [updateOpen, setUpdateOpen] = useState(false);
  const [mediaTarget, setMediaTarget] = useState<{ vm: VmSummary; target: string } | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [easyInstallOpen, setEasyInstallOpen] = useState(false);
  // Chosen from a folder's context menu, rather than the selected node.
  const [wizardFolder, setWizardFolder] = useState<string>();
  // File > Open: the disk the wizard starts from, and the browser's listing of files.
  const [wizardDisk, setWizardDisk] = useState<string | undefined>(undefined);
  const [pickingDisk, setPickingDisk] = useState(false);
  // File > Import: the file, and the browser's listing to choose it.
  const [importing, setImporting] = useState<string | null>(null);
  const [pickingImport, setPickingImport] = useState(false);
  const [scanOpen, setScanOpen] = useState(false);
  const [exportFor, setExportFor] = useState<string | null>(null);
  const [backupsFor, setBackupsFor] = useState<string | null>(null);
  const [filesFor, setFilesFor] = useState<{ uuid: string; paths: string[] } | null>(null);
  const [settingsFor, setSettingsFor] = useState<string | null>(null);
  const [guestToolsFor, setGuestToolsFor] = useState<string | null>(null);
  const [openVms, setOpenVms] = useState<string[]>([]);
  // Names given when a tab opens on a VM the list does not have yet (just created).
  const [tabNames, setTabNames] = useState<ReadonlyMap<string, string>>(new Map());
  const [activeTab, setActiveTab] = useState<string>(HOME_TAB);
  // The library follows the active tab: its VM selected, none on Home.
  const [syncedTab, setSyncedTab] = useState<string>(HOME_TAB);
  if (activeTab !== syncedTab) {
    setSyncedTab(activeTab);
    const elsewhere = isRemoteTab(activeTab) || isPeerId(activeTab) || activeTab === DESIGNER_TAB;
    setSelectedNode(activeTab === HOME_TAB || elsewhere ? null : `v:${activeTab}`);
  }
  // Quitting asks first what to do with the VMs still running.
  const [quitting, setQuitting] = useState(false);
  const [snapshotFor, setSnapshotFor] = useState<{ uuid: string; kind: SnapshotKind } | null>(null);
  // VM whose console fills the screen, and the window state to put back after.
  const [fullscreenVm, setFullscreenVm] = useState<string | null>(null);
  const windowWasFullscreen = useRef(false);
  const browserNoticeShown = useRef(false);
  const kvmNoticeShown = useRef(false);

  useEffect(refuseOtherFiles, []);
  useEffect(keepEscapeForLists, []);
  useEffect(() => {
    if (!info) return;
    // A guest keeps the language of their own browser.
    const language = info.role !== "owner" ? i18n.language : info.ui.language;
    nameUnits(info.ui.size_units);
    void i18n.changeLanguage(language);
    document.documentElement.lang = language;
    document.documentElement.dataset.mode = info.mode;
    if (info.ui.theme === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = info.ui.theme;
  }, [info, i18n]);

  const ui = info?.ui;
  useEffect(() => {
    if (ui) setConsoleMouse(ui);
  }, [ui]);

  const theme = info?.ui.theme;
  useEffect(() => (theme ? followTheme(theme) : undefined), [theme]);

  // Checked at each start: a kernel update can leave KVM unusable until a reboot.
  useEffect(() => {
    const kvm = info?.kvm;
    if (!kvm?.problem || (info !== null && info.role !== "owner") || kvmNoticeShown.current) return;
    kvmNoticeShown.current = true;
    notifyError(
      t("kvm.title"),
      new ApiError(0, `kvm.${kvm.problem}`, `${kvm.module}, kernel ${kvm.kernel}`),
    );
  }, [info, notifyError, t]);

  // A guest of LAN sharing manages VMs, not the host (F-102).
  const guest = info !== null && info.role !== "owner";

  const owner = info !== null && !guest;
  const { update, setUpdate } = useUpdate(owner);
  // Proposed once for each start, and never over the first-run assistant.
  const [proposal, setProposal] = useState<"waiting" | "shown" | "over">(() =>
    sessionStorage.getItem(PROPOSED) ? "over" : "waiting",
  );
  const toPropose =
    update !== null &&
    update.automatic &&
    update.newer &&
    !update.skipped &&
    !update.running &&
    update.installed === update.current &&
    !firstRunOpen;
  if (toPropose && proposal === "waiting" && !updateOpen) {
    setProposal("shown");
    setUpdateOpen(true);
  }
  useEffect(() => {
    setDiagnosticsOpener(owner ? () => setDiagnosticsOpen(true) : null);
    return () => setDiagnosticsOpener(null);
  }, [owner]);
  const installDriver = useDriver();
  useEffect(() => {
    setDriverInstaller(owner ? installDriver : null);
    return () => setDriverInstaller(null);
  }, [owner, installDriver]);

  // Preferences, Memory: the server says once when the running VMs go past the limit.
  useEffect(() => {
    if (!memoryOver || guest) return;
    notify(
      t("memory.overTitle"),
      t("memory.overText", {
        used: formatSize(memoryOver.used),
        limit: formatSize(memoryOver.limit),
      }),
    );
  }, [memoryOver, guest, notify, t]);

  // A VM can be missing from the list for a moment (renamed, defined elsewhere):
  // its tab keeps the last known name, and the list is fetched again.
  const missingTab =
    vms !== null &&
    openVms.some(
      (id) =>
        id !== DESIGNER_TAB &&
        !isRemoteTab(id) &&
        !isPeerId(id) &&
        !vms.some((vm) => vm.uuid === id),
    );
  useEffect(() => {
    if (missingTab) refresh();
  }, [missingTab, refresh]);

  // The desktop window hands its close button to the page, for that question.
  useEffect(() => {
    const api = window.pywebview?.api;
    if (!api?.guard_close) return;
    void api.guard_close(true);
    const onClose = () => {
      void api.close_answered?.();
      setQuitting(true);
    };
    window.addEventListener("kvmstudio:close", onClose);
    return () => window.removeEventListener("kvmstudio:close", onClose);
  }, [info]);

  // The window opened again while copies run: they are followed as before.
  const role = info?.role;
  const { track } = useTasks();
  useEffect(() => {
    if (role !== "owner") return;
    let gone = false;
    api.tasks().then(
      (list) => {
        if (gone) return;
        for (const task of list) {
          const name = t(`activity.task.${task.kind}`, { defaultValue: task.kind });
          const label = task.target
            ? t("activity.withDetail", { name, detail: task.target })
            : name;
          track(task, label, t("activity.taskDone", { label }), refresh);
        }
      },
      () => undefined,
    );
    return () => {
      gone = true;
    };
    // Once, when who we are is known: later tasks are tracked by what starts them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [role]);

  // The assistant opens by itself until a VM location is chosen.
  useEffect(() => {
    let cancelled = false;
    api
      .setup()
      .then((s) => {
        if (cancelled) return;
        if (s.needed) {
          setFirstRunOpen(true);
          return;
        }
        // Libvirt and KVM have their own notices.
        const problems = s.checks.filter((c) => INSTALLATION.has(c.id) && c.level !== "ok");
        if (problems.length > 0)
          notify(
            t("systemCheck.found"),
            problems
              .map((c) => t(`firstRun.check.${c.id}.${c.level}`, { detail: c.detail }))
              .join("\n"),
            { label: t("systemCheck.show"), run: () => setCheckOpen(true) },
          );
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
    // Once, at the start.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const logout = () => {
    api
      .logout()
      .catch(() => undefined)
      .finally(() => window.location.reload());
  };

  const toggle = (key: keyof Layout) => setLayout((l) => ({ ...l, [key]: !l[key] }));

  const openVm = (uuid: string, name?: string) => {
    if (name) setTabNames((names) => new Map(names).set(uuid, name));
    setOpenVms((tabs) => (tabs.includes(uuid) ? tabs : [...tabs, uuid]));
    setActiveTab(uuid);
  };

  const openTool = (id: Tool) =>
    id === "designer" ? openVm(DESIGNER_TAB, t("labs.title")) : setTool(id);

  const closeTab = (uuid: string) => {
    const index = openVms.indexOf(uuid);
    const rest = openVms.filter((id) => id !== uuid);
    setOpenVms(rest);
    if (activeTab === uuid) setActiveTab(rest[Math.min(index, rest.length - 1)] ?? HOME_TAB);
  };

  const {
    pve,
    dialogs: pveDialogs,
    connectPeer,
  } = usePveServers({
    enabled: info != null && !guest,
    library,
    localVms: vms,
    openTab: openVm,
    onPeer: (peer) => peers?.connected(peer),
  });
  const { peers, dialogs: peerDialogs } = usePeers({
    enabled: info != null && !guest,
    openTab: openVm,
    askPassword: connectPeer,
  });
  const vmActions = useVmActions();
  const everyVm = [...(vms ?? []), ...[...(peers?.vms.values() ?? [])].flat()];
  const vmByUuid = new Map(everyVm.map((vm) => [vm.uuid, vm]));
  const serverName = (tab: string) => {
    const server = findServer(pve, tab) ?? findPeer(peers, tab);
    return server && shownName(server);
  };
  const tabs = openVms.map((uuid) => ({
    id: uuid,
    label:
      (uuid === DESIGNER_TAB ? t("labs.title") : undefined) ??
      vmByUuid.get(uuid)?.name ??
      findRemote(pve, uuid)?.vm.name ??
      knownNames.get(uuid) ??
      serverName(uuid) ??
      tabNames.get(uuid) ??
      "",
  }));
  // Menu and toolbar act on the VM of the active tab, else on the library selection.
  const selectedVm = selectedNode?.startsWith("v:") ? selectedNode.slice(2) : "";
  const currentVm = vmByUuid.get(activeTab !== HOME_TAB ? activeTab : selectedVm) ?? null;
  const currentRemote = findRemote(pve, activeTab);
  const powerTarget: PowerTarget | null = currentRemote
    ? {
        name: currentRemote.vm.name,
        allows: (action) => remoteAllows(currentRemote, action),
        power: (action) => pve?.power(currentRemote, action),
      }
    : currentVm && {
        name: currentVm.name,
        allows: (action) => vmAllows(currentVm, action),
        power: (action) => vmActions.power(currentVm, action),
      };
  const { drives, reload: reloadDrives } = useCdroms(currentVm);
  const { devices: usb, needsDriver: needsUsbDriver, reload: reloadUsb } = useUsb(currentVm);
  const vmConsole = useConsole(currentRemote ? activeTab : currentVm?.uuid);
  const allTabs = [HOME_TAB, ...openVms];
  const tabBar = info?.ui.vm_tabs ?? false;
  const cycleTab = (delta: number) => {
    const at = allTabs.indexOf(activeTab);
    setActiveTab(allTabs[(at + delta + allTabs.length) % allTabs.length] ?? HOME_TAB);
  };
  // Leaving the VM tab, or the VM stopping, ends the console full screen.
  const consoleFullscreen =
    fullscreenVm !== null &&
    activeTab === fullscreenVm &&
    ["running", "paused"].includes((vmByUuid.get(fullscreenVm) ?? currentRemote?.vm)?.state ?? "")
      ? fullscreenVm
      : null;
  const exitConsoleFullscreen = useCallback(() => setFullscreenVm(null), []);
  const closeSnapshot = useCallback(() => setSnapshotFor(null), []);
  // The window goes back to how it was once the console full screen ends.
  const wasConsoleFullscreen = useRef(false);
  useEffect(() => {
    if (wasConsoleFullscreen.current && !consoleFullscreen) {
      void setFullscreen(windowWasFullscreen.current);
    }
    wasConsoleFullscreen.current = consoleFullscreen !== null;
  }, [consoleFullscreen]);
  const consoleFullscreenFor = vmConsole && activeTab !== HOME_TAB ? activeTab : null;
  const toggleConsoleFullscreen = () => {
    if (consoleFullscreen) {
      exitConsoleFullscreen();
      return;
    }
    if (!consoleFullscreenFor) return;
    setFullscreenVm(consoleFullscreenFor);
    void setFullscreen(true).then((before) => {
      windowWasFullscreen.current = before;
    });
    if (browserFullscreen() && !browserNoticeShown.current) {
      browserNoticeShown.current = true;
      notify(
        t("console.fullscreenBrowserTitle"),
        t(
          keyboardLockAvailable() ? "console.fullscreenBrowserLocked" : "console.fullscreenBrowser",
        ),
      );
    }
  };
  // In a browser, Escape (imposed) leaves full screen: follow it.
  useEffect(() => {
    if (!consoleFullscreen || !browserFullscreen()) return;
    const onChange = () => {
      if (!document.fullscreenElement) setFullscreenVm(null);
    };
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, [consoleFullscreen]);

  const openWizard = () => {
    if (onlyLooks()) notify(t("errors.auth.viewer_forbidden"));
    else if (onlySomeVms()) notify(t("errors.auth.limited"));
    else setWizardOpen(true);
  };
  const startFromDisk = (path: string) => {
    setWizardDisk(path);
    setWizardOpen(true);
  };
  const openEasyInstall =
    guest || !features().easy_install ? undefined : () => setEasyInstallOpen(true);
  const openDisk = () => {
    const native = filePicker("disk");
    if (native) void native(library?.root ?? null).then((path) => path && startFromDisk(path));
    else setPickingDisk(true);
  };

  const importFile = () => {
    const native = filePicker("appliance");
    if (native) void native(null).then((path) => path && setImporting(path));
    else setPickingImport(true);
  };

  useShortcuts({
    newVm: openWizard,
    closeTab: () => activeTab !== HOME_TAB && closeTab(activeTab),
    nextTab: () => cycleTab(1),
    previousTab: () => cycleTab(-1),
    preferences: () => !guest && setPreferencesOpen(true),
    settings: () => {
      if (currentRemote) pve?.settings(currentRemote);
      else if (currentVm) setSettingsFor(currentVm.uuid);
    },
    grab: () => vmConsole?.grab(),
    consoleFullscreen: toggleConsoleFullscreen,
    appFullscreen: toggleFullscreen,
  });
  // A keyboard or a mouse the host would lose: asked first.
  const [usbAsked, setUsbAsked] = useState<{ vm: VmSummary; device: UsbDevice } | null>(null);
  const toggleUsb = (vm: VmSummary, device: UsbDevice, connect: boolean, sure = false) => {
    const title = t(connect ? "menu.usbConnectFailed" : "menu.usbDisconnectFailed", {
      device: device.name,
      name: vm.name,
    });
    if (connect && device.mountpoints.length) {
      // The host keeps a mounted device; the backend refuses it as well.
      notify(title, t("menu.usbMountedRefused", { path: device.mountpoints.join(", ") }));
      return;
    }
    if (connect && device.is_input && !sure) {
      setUsbAsked({ vm, device });
      return;
    }
    return (
      connect
        ? api.connectUsb(vm.uuid, device.bus, device.device)
        : api.disconnectUsb(vm.uuid, device.bus, device.device)
    )
      .catch((err: unknown) => notifyError(title, err))
      .finally(reloadUsb);
  };

  const setMedia = (vm: VmSummary, target: string, path: string | null) => {
    api
      .changeMedia(vm.uuid, target, path)
      .then(reloadDrives)
      .catch((err: unknown) => notifyError(t("iso.changeFailed", { name: vm.name }), err));
  };
  // A LAN guest keeps the default list: Preferences belong to the owner.
  const hotkeys = (!guest && info?.ui.hotkeys) || DEFAULT_HOTKEYS;
  const canCopy = pve?.servers.some(takesCopies) ?? false;
  const vmCommands: VmCommands = {
    openTab: (vm) => openVm(vm.uuid, vm.name),
    settings: (vm) => setSettingsFor(vm.uuid),
    snapshots: (vm) => setSnapshotFor({ uuid: vm.uuid, kind: "manager" }),
    guestTools: (vm) => setGuestToolsFor(vm.uuid),
    changeMedia: (vm, target) => setMediaTarget({ vm, target }),
    eject: (vm, target) => setMedia(vm, target, null),
    usb: (vm, device, connect) => void toggleUsb(vm, device, connect),
    exportVm: guest ? undefined : (vm) => setExportFor(vm.uuid),
    backups: guest ? undefined : (vm) => setBackupsFor(vm.uuid),
    files: guest ? undefined : (vm, paths) => setFilesFor({ uuid: vm.uuid, paths: paths ?? [] }),
    toPeer: peers?.peers.some((p) => p.connected) ? (vm) => peers.upload(vm) : undefined,
    fromPeer: peers ? peers.download : undefined,
    pluginAction: guest
      ? undefined
      : (vm, plugin, action, name) => {
          const title = `${name}: ${vm.name}`;
          api.pluginAction(plugin, action, vm.uuid).then(
            (task) => track(task, title, (result) => (result.message as string) || title),
            (err: unknown) => notifyError(title, err),
          );
        },
    toServer: canCopy ? (vm) => pve?.copyTo([{ local: vm }]) : undefined,
  };

  if (error?.code === "auth.invalid_token") {
    return (
      <div className="session-error">
        <ErrorMessage error={error} />
      </div>
    );
  }

  return (
    <LibraryActionsProvider
      library={library}
      hostFiles={!guest}
      onNewVm={(folder) => {
        setWizardFolder(folder);
        openWizard();
      }}
      onSnapshots={(vm) => setSnapshotFor({ uuid: vm.uuid, kind: "manager" })}
    >
      <PveContext.Provider value={pve}>
        <PeersContext.Provider value={peers}>
          <VmCommandsContext.Provider value={vmCommands}>
            <TutorialProvider
              asked={tutorial}
              onShown={tutorialShown}
              offered={!guest && (info?.ui.tutorials ?? false)}
            >
              <ClipboardNoticeContext.Provider value={info?.ui.clipboard_notice ?? true}>
                <HotkeysContext.Provider value={hotkeys}>
                  <div className="app">
                    <MenuBar
                      layout={layout}
                      onToggle={toggle}
                      onAbout={() => setAboutOpen(true)}
                      onActivity={guest ? undefined : () => setActivityOpen(true)}
                      onNetworkEditor={guest ? undefined : () => setNetworkEditorOpen(true)}
                      onPreferences={guest ? undefined : () => setPreferencesOpen(true)}
                      onFirstRun={guest ? undefined : () => setFirstRunOpen(true)}
                      onTutorials={guest ? undefined : () => setTutorialsOpen(true)}
                      onSystemCheck={guest ? undefined : () => setCheckOpen(true)}
                      onDiagnostics={guest ? undefined : () => setDiagnosticsOpen(true)}
                      onTool={guest ? undefined : openTool}
                      onUpdate={guest ? undefined : () => setUpdateOpen(true)}
                      newVersion={update?.newer ? update.latest : undefined}
                      version={info?.version}
                      onLogout={guest ? logout : undefined}
                      guestLanguage={
                        guest
                          ? {
                              current: i18n.language,
                              onChange: (language) => {
                                storeGuestLanguage(language);
                                nameUnits(info.ui.size_units);
                                void i18n.changeLanguage(language);
                                document.documentElement.lang = language;
                              },
                            }
                          : undefined
                      }
                      onNewVm={openWizard}
                      onEasyInstall={openEasyInstall}
                      onOpenDisk={onlyLooks() || onlySomeVms() ? undefined : openDisk}
                      onImport={guest ? undefined : importFile}
                      onScan={guest ? undefined : () => setScanOpen(true)}
                      onConnect={pve ? () => pve.connect() : undefined}
                      onFullscreen={consoleFullscreenFor ? toggleConsoleFullscreen : undefined}
                      onAppFullscreen={toggleFullscreen}
                      onGoHome={() => setActiveTab(HOME_TAB)}
                      onCloseTab={activeTab !== HOME_TAB ? () => closeTab(activeTab) : undefined}
                      onNextTab={allTabs.length > 1 ? () => cycleTab(1) : undefined}
                      onPreviousTab={allTabs.length > 1 ? () => cycleTab(-1) : undefined}
                      tabs={[{ id: HOME_TAB, label: t("home.tab") }, ...tabs]}
                      activeTab={activeTab}
                      onActivateTab={setActiveTab}
                      onQuit={
                        info?.mode === "desktop" && desktopWindow()
                          ? () => setQuitting(true)
                          : undefined
                      }
                      drives={drives}
                      usb={usb}
                      needsUsbDriver={needsUsbDriver}
                      onMenuOpen={(menu) => menu === "vm" && reloadUsb()}
                      vm={currentVm}
                      remoteEntries={
                        pve && currentRemote ? remoteMenu(currentRemote, pve, t) : undefined
                      }
                    />
                    {layout.toolbar && (
                      <Toolbar
                        libraryVisible={layout.library}
                        onToggleLibrary={() => toggle("library")}
                        vm={powerTarget}
                        vmConsole={vmConsole}
                        onFullscreen={consoleFullscreenFor ? toggleConsoleFullscreen : undefined}
                        onSnapshot={
                          currentRemote
                            ? keepsSnapshots(currentRemote)
                              ? (kind) => pve?.snapshots(currentRemote, kind)
                              : undefined
                            : currentVm && !currentVm.template
                              ? (kind) => setSnapshotFor({ uuid: currentVm.uuid, kind })
                              : undefined
                        }
                      />
                    )}
                    <div className="app-body">
                      {layout.library && (
                        <LibraryPanel
                          vms={vms}
                          library={library}
                          loading={loading}
                          error={error}
                          selected={selectedNode}
                          activeTab={activeTab}
                          onSelect={(id) => {
                            setSelectedNode(id);
                            // Without a tab bar, My Computer is the way back to Home.
                            if (id === ROOT_ID && !tabBar) setActiveTab(HOME_TAB);
                          }}
                          onOpen={(uuid) => openVm(uuid, vmByUuid.get(uuid)?.name)}
                          onRepair={guest ? undefined : () => setCheckOpen(true)}
                          onRefresh={() => {
                            refresh();
                            pve?.refresh();
                            peers?.refresh();
                          }}
                          onClose={() => toggle("library")}
                        />
                      )}
                      <main className="workspace">
                        {tabBar && (
                          <TabBar
                            tabs={tabs}
                            active={activeTab}
                            onActivate={setActiveTab}
                            onClose={closeTab}
                          />
                        )}
                        <div className="workspace-content" hidden={activeTab !== HOME_TAB}>
                          <HomeTab
                            onNewVm={openWizard}
                            onEasyInstall={openEasyInstall}
                            onConnect={pve ? () => pve.connect() : undefined}
                            manages={info != null && !guest}
                            showUsage={info != null && activeTab === HOME_TAB}
                          />
                        </div>
                        {/* VM tabs stay mounted so their console keeps its connection. */}
                        {openVms.map((uuid) => (
                          <div
                            key={uuid}
                            className={
                              uuid === consoleFullscreen
                                ? "workspace-content workspace-fullscreen"
                                : "workspace-content"
                            }
                            hidden={activeTab !== uuid}
                          >
                            {isServerTab(uuid) ? (
                              <ServerTab
                                server={findServer(pve, uuid)}
                                active={uuid === activeTab}
                              />
                            ) : isRemoteTab(uuid) ? (
                              <PveVmTab remote={findRemote(pve, uuid)} />
                            ) : isPeerTab(uuid) ? (
                              <PeerTab peer={findPeer(peers, uuid)} active={uuid === activeTab} />
                            ) : uuid === DESIGNER_TAB ? (
                              <LabDesigner
                                active={uuid === activeTab}
                                folders={library?.folders ?? []}
                                onNewVm={(folder) => {
                                  setWizardFolder(folder);
                                  setWizardOpen(true);
                                }}
                                onOpenVm={openVm}
                              />
                            ) : (
                              <VmTab
                                vm={vmByUuid.get(uuid)}
                                onSettings={() => setSettingsFor(uuid)}
                              />
                            )}
                          </div>
                        ))}
                      </main>
                    </div>
                    {layout.statusBar && (
                      <StatusBar
                        info={info}
                        vms={vms}
                        libvirtLost={libvirtLost}
                        connection={connectionOf(activeTab, pve, peers)}
                        vmConsole={activeTab !== HOME_TAB ? vmConsole : null}
                        onTasks={() => setTasksOpen(true)}
                      />
                    )}
                    {tutorialsOpen && (
                      <TutorialsDialog
                        onStart={(id) => {
                          setTutorialsOpen(false);
                          setTutorial(id);
                          if (id === "diagnostics") setDiagnosticsOpen(true);
                          else openTool(id);
                        }}
                        onClose={() => setTutorialsOpen(false)}
                      />
                    )}
                    {diagnosticsOpen && (
                      <DiagnosticsDialog onClose={() => setDiagnosticsOpen(false)} />
                    )}
                    <ToolWindows tool={tool} onClose={() => setTool(null)} />
                    {updateOpen && (
                      <UpdateDialog
                        known={update}
                        proposed={proposal === "shown"}
                        onState={setUpdate}
                        onClose={() => {
                          setUpdateOpen(false);
                          setProposal("over");
                          sessionStorage.setItem(PROPOSED, "yes");
                        }}
                      />
                    )}
                    {tasksOpen && (
                      <TasksDialog
                        onActivity={
                          guest
                            ? undefined
                            : () => {
                                setTasksOpen(false);
                                setActivityOpen(true);
                              }
                        }
                        onClose={() => setTasksOpen(false)}
                      />
                    )}
                    {activityOpen && <ActivityDialog onClose={() => setActivityOpen(false)} />}
                    {consoleFullscreen && powerTarget && (
                      <FullscreenBar
                        vm={powerTarget}
                        vmConsole={vmConsole}
                        onExit={exitConsoleFullscreen}
                      />
                    )}
                    <AboutDialog
                      open={aboutOpen}
                      onOpenChange={setAboutOpen}
                      version={info?.version}
                    />
                    {networkEditorOpen && (
                      <NetworkEditor onClose={() => setNetworkEditorOpen(false)} />
                    )}
                    {settingsFor && vmByUuid.get(settingsFor) && (
                      <VmSettings
                        owner={!guest}
                        vm={vmByUuid.get(settingsFor) as VmSummary}
                        onClose={() => setSettingsFor(null)}
                      />
                    )}
                    {backupsFor && vmByUuid.get(backupsFor) && (
                      <BackupsDialog
                        vm={vmByUuid.get(backupsFor) as VmSummary}
                        onRestore={(file) => {
                          setBackupsFor(null);
                          setImporting(file);
                        }}
                        onClose={() => setBackupsFor(null)}
                      />
                    )}
                    {exportFor && vmByUuid.get(exportFor) && (
                      <ExportDialog
                        vm={vmByUuid.get(exportFor) as VmSummary}
                        start={library?.root ?? null}
                        onClose={() => setExportFor(null)}
                      />
                    )}
                    {usbAsked && (
                      <ConfirmDialog
                        title={t("menu.usbInputTitle", {
                          device: usbAsked.device.name,
                          name: usbAsked.vm.name,
                        })}
                        confirmLabel={t("menu.usbInputConfirm")}
                        onConfirm={async () => toggleUsb(usbAsked.vm, usbAsked.device, true, true)}
                        onClose={() => setUsbAsked(null)}
                      >
                        <p>{t("menu.usbInputBody")}</p>
                      </ConfirmDialog>
                    )}
                    {filesFor && vmByUuid.get(filesFor.uuid) && (
                      <GuestFilesDialog
                        name={vmByUuid.get(filesFor.uuid)?.name ?? ""}
                        initial={filesFor.paths}
                        access={{
                          send: (paths, folder, replace) =>
                            api.sendFile(filesFor.uuid, { paths, folder, replace }),
                          fetch: (paths, folder) => api.fetchFile(filesFor.uuid, { paths, folder }),
                        }}
                        onClose={() => setFilesFor(null)}
                      />
                    )}
                    {!guest && <PluginWindow />}
                    {pveDialogs}
                    {peerDialogs}
                    {guestToolsFor && vmByUuid.get(guestToolsFor) && (
                      <GuestToolsDialog
                        name={vmByUuid.get(guestToolsFor)?.name ?? ""}
                        running={vmByUuid.get(guestToolsFor)?.state === "running"}
                        at={vmPath(guestToolsFor)}
                        onClose={() => setGuestToolsFor(null)}
                      />
                    )}
                    {wizardOpen && (
                      <NewVmWizard
                        library={library}
                        vms={vms ?? []}
                        initialFolder={
                          wizardFolder ??
                          (selectedNode?.startsWith("f:") ? selectedNode.slice(2) : "")
                        }
                        initialDisk={wizardDisk}
                        onCreated={(uuid, name) => {
                          refresh();
                          openVm(uuid, name);
                        }}
                        onClose={() => {
                          setWizardOpen(false);
                          setWizardDisk(undefined);
                          setWizardFolder(undefined);
                        }}
                      />
                    )}
                    {easyInstallOpen && (
                      <EasyInstallDialog
                        library={library}
                        vms={vms ?? []}
                        initialFolder={selectedNode?.startsWith("f:") ? selectedNode.slice(2) : ""}
                        onCreated={(uuid, name) => {
                          refresh();
                          openVm(uuid, name);
                        }}
                        onClose={() => setEasyInstallOpen(false)}
                      />
                    )}
                    {scanOpen && (
                      <ScanDialog
                        start={library?.root ?? null}
                        onClose={() => setScanOpen(false)}
                      />
                    )}
                    {importing && (
                      <ImportDialog
                        path={importing}
                        library={library}
                        initialFolder={selectedNode?.startsWith("f:") ? selectedNode.slice(2) : ""}
                        taken={(vms ?? []).map((vm) => vm.name)}
                        onImported={(uuid, name) => {
                          refresh();
                          openVm(uuid, name);
                        }}
                        onClose={() => setImporting(null)}
                      />
                    )}
                    {pickingImport && (
                      <PathPicker
                        kind="appliance"
                        title={t("import.pick")}
                        start={null}
                        onChoose={(path) => {
                          setPickingImport(false);
                          setImporting(path);
                        }}
                        onClose={() => setPickingImport(false)}
                      />
                    )}
                    {pickingDisk && (
                      <PathPicker
                        kind="disk"
                        title={t("files.openDisk")}
                        start={library?.root ?? null}
                        onChoose={(path) => {
                          setPickingDisk(false);
                          startFromDisk(path);
                        }}
                        onClose={() => setPickingDisk(false)}
                      />
                    )}
                    {mediaTarget && (
                      <IsoPicker
                        scope={mediaTarget.vm.uuid}
                        title={t("iso.titleFor", {
                          name: mediaTarget.vm.name,
                          target: mediaTarget.target,
                        })}
                        onPick={(path) => {
                          setMedia(mediaTarget.vm, mediaTarget.target, path);
                          setMediaTarget(null);
                        }}
                        onClose={() => setMediaTarget(null)}
                      />
                    )}
                    {preferencesOpen && (
                      <PreferencesDialog
                        onClose={() => setPreferencesOpen(false)}
                        onSaved={refresh}
                        onScan={() => {
                          setPreferencesOpen(false);
                          setScanOpen(true);
                        }}
                      />
                    )}
                    {snapshotFor && vmByUuid.get(snapshotFor.uuid) && (
                      <SnapshotRequest
                        vm={vmByUuid.get(snapshotFor.uuid) as VmSummary}
                        kind={snapshotFor.kind}
                        onClose={closeSnapshot}
                      />
                    )}
                    {quitting && (
                      <CloseDialog
                        reason="quit"
                        onCancel={() => setQuitting(false)}
                        onProceed={() => void window.pywebview?.api?.close_window?.()}
                      />
                    )}
                    {checkOpen && (
                      <SystemCheckDialog onRepaired={refresh} onClose={() => setCheckOpen(false)} />
                    )}
                    {firstRunOpen && (
                      <FirstRunWizard onClose={() => setFirstRunOpen(false)} onSaved={refresh} />
                    )}
                  </div>
                </HotkeysContext.Provider>
              </ClipboardNoticeContext.Provider>
            </TutorialProvider>
          </VmCommandsContext.Provider>
        </PeersContext.Provider>
      </PveContext.Provider>
    </LibraryActionsProvider>
  );
}
