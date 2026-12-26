import { LabLibraryDialog } from "../features/lab-designer/LabLibraryDialog";
import { PluginsDialog } from "../features/plugins/PluginsDialog";
import { ScriptsDialog } from "../features/scripts/ScriptsDialog";
import type { Tool } from "./tools";

/** The windows of the Tools menu: one at a time. The designer has a tab instead. */
export function ToolWindows({ tool, onClose }: { tool: Tool | null; onClose: () => void }) {
  if (tool === "labs") return <LabLibraryDialog onClose={onClose} />;
  if (tool === "scripts") return <ScriptsDialog onClose={onClose} />;
  if (tool === "plugins") return <PluginsDialog onClose={onClose} />;
  return null;
}
