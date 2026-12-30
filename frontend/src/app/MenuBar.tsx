import * as Menubar from "@radix-ui/react-menubar";
import { useTranslation } from "react-i18next";

import type { CdromDevice, UsbDevice, VmSummary } from "../api/client";
import { MenuEntries } from "../components/MenuEntries";
import { type MenuEntry as Entry, item, sep, sub } from "../components/menuModel";
import { DOCS_URL, NEW_ISSUE_URL } from "../brand";
import { openLink } from "../platform/links";
import { LANGUAGE_NAMES, languages, type Language } from "../i18n";
import { setAutofit, useAutofit } from "../features/console/consoleRegistry";
import { useViewers } from "../features/console/viewers";
import { useVmMenu } from "../features/vm/vmMenu";
import type { Layout } from "./App";
import { appWindows, openPluginWindow, usePlugins } from "../features/plugins/pluginStore";
import { TOOLS, type Tool } from "./tools";
import "./MenuBar.css";

interface Props {
  layout: Layout;
  onToggle: (key: keyof Layout) => void;
  onAbout: () => void;
  /** What was done, and what is under way: the owner's. */
  onActivity?: () => void;
  /** Host settings: none for a guest of LAN sharing. */
  onNetworkEditor?: () => void;
  onPreferences?: () => void;
  onFirstRun?: () => void;
  onTutorials?: () => void;
  onSystemCheck?: () => void;
  onDiagnostics?: () => void;
  /** The windows of the Tools menu: the owner's. */
  onTool?: (tool: Tool) => void;
  /** Help > Check for Updates, and the newer version when there is one. */
  onUpdate?: () => void;
  newVersion?: string;
  version?: string;
  /** Guest of LAN sharing: ends the session. */
  onLogout?: () => void;
  /** Guest of LAN sharing: their own language, the only setting they have. */
  guestLanguage?: { current: string; onChange: (language: Language) => void };
  onNewVm: () => void;
  /** A VM whose system installs itself: the owner's. */
  onEasyInstall?: () => void;
  /** File > Open: a disk image to build a VM around. */
  onOpenDisk?: () => void;
  /** File > Import: an OVA, an OVF or a disk made elsewhere. */
  onImport?: () => void;
  /** Host files: none for a guest of LAN sharing. */
  onScan?: () => void;
  /** Proxmox VE servers: the owner's. */
  onConnect?: () => void;
  onFullscreen?: () => void;
  onAppFullscreen: () => void;
  onGoHome: () => void;
  onCloseTab?: () => void;
  onNextTab?: () => void;
  onPreviousTab?: () => void;
  /** Open tabs, Home first, for the Tabs menu. */
  tabs: { id: string; label: string }[];
  activeTab: string;
  onActivateTab: (id: string) => void;
  /** Closes the window; only in window mode. */
  onQuit?: () => void;
  drives: CdromDevice[];
  /** USB devices of the host: connected to this VM, or not. */
  usb: UsbDevice[];
  /** Windows lends no USB device before UsbDk is installed. */
  needsUsbDriver?: boolean;
  /** A menu of the bar opened (its key), to refresh what it lists. */
  onMenuOpen?: (menu: string) => void;
  vm: VmSummary | null;
  /** Entries of the VM menu when the VM in sight is on a server. */
  remoteEntries?: Entry[];
}

export function MenuBar({
  layout,
  onToggle,
  onAbout,
  onActivity,
  onNetworkEditor,
  onPreferences,
  onFirstRun,
  onTutorials,
  onSystemCheck,
  onDiagnostics,
  onTool,
  onUpdate,
  newVersion,
  version,
  onLogout,
  guestLanguage,
  onNewVm,
  onEasyInstall,
  onOpenDisk,
  onImport,
  onScan,
  onConnect,
  onFullscreen,
  onAppFullscreen,
  onGoHome,
  onCloseTab,
  onNextTab,
  onPreviousTab,
  tabs,
  activeTab,
  onActivateTab,
  onQuit,
  drives,
  usb,
  needsUsbDriver,
  onMenuOpen,
  vm,
  remoteEntries,
}: Props) {
  const { t } = useTranslation();
  usePlugins();
  const autofit = useAutofit();
  const shared = useViewers(vm?.uuid ?? "") >= 2;
  const m = (key: string) => t(`menu.${key}`);
  const vmEntries = useVmMenu(vm, drives, usb, needsUsbDriver);
  const check = (key: keyof Layout): Entry => ({
    kind: "check",
    label: m(key),
    checked: layout[key],
    onChange: () => onToggle(key),
    keepOpen: true,
  });

  // Only what works is listed: features still to come have no entry at all.
  const pluginMenus = new Map<string, Entry[]>();
  for (const offer of appWindows())
    pluginMenus.set(offer.menu, [
      ...(pluginMenus.get(offer.menu) ?? []),
      item(offer.name, undefined, () => openPluginWindow({ ...offer, place: {} })),
    ]);
  const inTools = pluginMenus.get("") ?? [];
  pluginMenus.delete("");
  const menus: [string, Entry[], string?][] = [
    [
      "file",
      [
        item(m("newVm"), ["Ctrl", "N"], onNewVm),
        ...(onEasyInstall ? [item(m("easyInstall"), undefined, onEasyInstall)] : []),
        item(m("open"), undefined, onOpenDisk),
        ...(onImport ? [item(m("import"), undefined, onImport)] : []),
        ...(onScan ? [item(m("scan"), undefined, onScan)] : []),
        ...(onConnect ? [item(m("connect"), undefined, onConnect)] : []),
        sep,
        item(m("closeTab"), ["Ctrl", "W"], onCloseTab),
        ...(onQuit ? [sep, item(m("quit"), undefined, onQuit)] : []),
        ...(onLogout ? [sep, item(m("logout"), undefined, onLogout)] : []),
      ],
    ],
    [
      "edit",
      guestLanguage
        ? [
            // The host's settings stay out of reach, greyed out.
            item(m("networkEditor")),
            item(m("preferences"), ["Ctrl", "P"]),
            sep,
            sub(
              m("language"),
              languages.map((language) => ({
                kind: "check" as const,
                // Each language under its own name, whatever the current one.
                label: LANGUAGE_NAMES[language],
                checked: guestLanguage.current === language,
                onChange: () => guestLanguage.onChange(language),
              })),
            ),
          ]
        : [
            ...(onNetworkEditor ? [item(m("networkEditor"), undefined, onNetworkEditor)] : []),
            ...(onPreferences ? [item(m("preferences"), ["Ctrl", "P"], onPreferences)] : []),
          ],
    ],
    [
      "view",
      [
        item(m("fullscreen"), ["Ctrl", "Alt", "Enter"], onFullscreen),
        item(m("appFullscreen"), ["F11"], onAppFullscreen),
        {
          kind: "check",
          label: m("autofit"),
          checked: autofit,
          onChange: () => setAutofit(!autofit),
          keepOpen: true,
          disabled: shared,
          hint: m("autofitShared"),
        },
        sep,
        sub(m("customize"), [check("library"), check("toolbar"), check("statusBar")]),
      ],
    ],
    ["vm", remoteEntries ?? vmEntries],
    [
      "tabs",
      [
        ...tabs.map((tab) => ({
          kind: "check" as const,
          label: tab.label,
          checked: tab.id === activeTab,
          onChange: () => onActivateTab(tab.id),
        })),
        sep,
        item(m("goHome"), undefined, onGoHome),
        sep,
        item(m("nextTab"), ["Ctrl", "Tab"], onNextTab),
        item(m("previousTab"), ["Ctrl", "Shift", "Tab"], onPreviousTab),
      ],
    ],
    [
      "tools",
      onTool
        ? [
            ...TOOLS.map((tool) => item(m(`tool.${tool}`), undefined, () => onTool(tool))),
            ...(inTools.length > 0 ? [sep, ...inTools] : []),
          ]
        : [],
    ],
    ...[...pluginMenus].map(([name, entries]): [string, Entry[], string] => [
      `plugin ${name}`,
      entries,
      name,
    ]),
    [
      "help",
      [
        item(m("documentation"), undefined, () => openLink(DOCS_URL)),
        ...(onActivity ? [item(m("activity"), undefined, onActivity)] : []),
        ...(onTutorials ? [item(m("tutorials"), undefined, onTutorials)] : []),
        ...(onFirstRun ? [item(m("firstRun"), undefined, onFirstRun)] : []),
        ...(onSystemCheck ? [item(m("systemCheck"), undefined, onSystemCheck)] : []),
        ...(onDiagnostics ? [item(m("diagnostics"), undefined, onDiagnostics)] : []),
        ...(onUpdate
          ? [
              sep,
              item(
                newVersion ? t("menu.updateTo", { version: newVersion }) : m("checkUpdate"),
                undefined,
                onUpdate,
              ),
            ]
          : []),
        sep,
        item(m("reportBug"), undefined, () =>
          openLink(`${NEW_ISSUE_URL}?template=bug_report.yml&version=${version ?? ""}`),
        ),
        item(m("requestFeature"), undefined, () =>
          openLink(`${NEW_ISSUE_URL}?template=feature_request.yml`),
        ),
        sep,
        item(m("about"), undefined, onAbout),
      ],
    ],
  ];

  return (
    <Menubar.Root className="menubar" onValueChange={(menu) => menu && onMenuOpen?.(menu)}>
      {menus
        .filter(([, entries]) => entries.length > 0)
        .map(([key, entries, name]) => (
          <Menubar.Menu key={key} value={key}>
            <Menubar.Trigger className="menubar-trigger">
              {name ?? m(key)}
              {key === "help" && newVersion && (
                <span
                  className="menubar-mark"
                  role="img"
                  aria-label={t("menu.updateTo", { version: newVersion })}
                />
              )}
            </Menubar.Trigger>
            <Menubar.Portal>
              <Menubar.Content className="menu" align="start" sideOffset={0}>
                <MenuEntries entries={entries} kind="menubar" />
              </Menubar.Content>
            </Menubar.Portal>
          </Menubar.Menu>
        ))}
    </Menubar.Root>
  );
}
