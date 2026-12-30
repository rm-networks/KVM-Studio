import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useTranslation } from "react-i18next";

import {
  Camera,
  ChevronDown,
  History,
  Keyboard,
  ListTree,
  type Icon,
  FullScreen,
  Panel,
  Play,
} from "../icons";
import type { ConsoleHandle } from "../features/console/consoleRegistry";
import { SendKeyItems } from "../features/console/SendKeyItems";
import { powerActions, type PowerTarget } from "../features/vm/power";
import { appWindows, openPluginWindow, usePlugins } from "../features/plugins/pluginStore";
import type { SnapshotKind } from "../features/snapshots/SnapshotRequest";

import "./Toolbar.css";

interface Props {
  libraryVisible: boolean;
  onToggleLibrary: () => void;
  vm: PowerTarget | null;
  vmConsole: ConsoleHandle | null;
  onFullscreen?: () => void;
  onSnapshot?: (kind: SnapshotKind) => void;
}

interface ToolProps {
  icon: Icon;
  label: string;
  onClick?: () => void;
  pressed?: boolean;
  narrow?: boolean;
}

function Tool({ icon: Icon, label, onClick, pressed, narrow }: ToolProps) {
  return (
    <button
      type="button"
      className={narrow ? "icon-button tool-narrow" : "icon-button"}
      title={label}
      aria-label={label}
      aria-pressed={pressed}
      disabled={!onClick}
      onClick={onClick}
    >
      <Icon />
    </button>
  );
}

export function Toolbar({
  libraryVisible,
  onToggleLibrary,
  vm,
  vmConsole,
  onFullscreen,
  onSnapshot,
}: Props) {
  const { t } = useTranslation();
  usePlugins();
  const windows = appWindows().filter((offer) => offer.button);
  const l = (key: string) => t(`toolbar.${key}`);

  return (
    <div className="toolbar" role="toolbar">
      <Tool
        icon={Play}
        label={l("start")}
        onClick={vm?.allows("start") ? () => vm.power("start") : undefined}
      />
      <DropdownMenu.Root>
        <DropdownMenu.Trigger
          className="icon-button tool-narrow"
          title={l("powerMenu")}
          aria-label={l("powerMenu")}
          disabled={!vm}
        >
          <ChevronDown />
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content className="menu" align="start" sideOffset={2}>
            {powerActions((a) => vm?.allows(a) ?? false).map((action) => (
              <DropdownMenu.Item
                key={action}
                className="menu-item"
                disabled={!vm?.allows(action)}
                onSelect={() => vm?.power(action)}
              >
                <span className="menu-indicator" />
                <span className="menu-label">{t(`power.${action}`)}</span>
              </DropdownMenu.Item>
            ))}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <span className="toolbar-separator" />
      <DropdownMenu.Root>
        <DropdownMenu.Trigger
          className="icon-button"
          title={l("sendKey")}
          aria-label={l("sendKey")}
          disabled={!vmConsole}
        >
          <Keyboard />
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content className="menu" align="start" sideOffset={2}>
            <SendKeyItems vmConsole={vmConsole} />
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <span className="toolbar-separator" />
      <Tool
        icon={Camera}
        label={l("snapshot")}
        onClick={onSnapshot ? () => onSnapshot("take") : undefined}
      />
      <Tool
        icon={History}
        label={l("revert")}
        onClick={onSnapshot ? () => onSnapshot("revert") : undefined}
      />
      <Tool
        icon={ListTree}
        label={l("snapshotManager")}
        onClick={onSnapshot ? () => onSnapshot("manager") : undefined}
      />
      <span className="toolbar-separator" />
      <Tool icon={Panel} label={l("library")} pressed={libraryVisible} onClick={onToggleLibrary} />
      <Tool icon={FullScreen} label={l("fullscreen")} onClick={onFullscreen} />
      {windows.length > 0 && <span className="toolbar-separator" />}
      {windows.map((offer) => (
        <button
          key={`${offer.plugin} ${offer.number}`}
          type="button"
          className="icon-button tool-named"
          onClick={() => openPluginWindow({ ...offer, place: {} })}
        >
          {offer.name}
        </button>
      ))}
    </div>
  );
}
