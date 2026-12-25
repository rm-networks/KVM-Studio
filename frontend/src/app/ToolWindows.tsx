import { LabDesigner, type DesignerActions } from "../features/lab-designer/LabDesigner";
import { LabLibraryDialog } from "../features/lab-designer/LabLibraryDialog";
import { PluginsDialog } from "../features/plugins/PluginsDialog";
import { ScriptsDialog } from "../features/scripts/ScriptsDialog";
import type { Tool } from "./tools";

/** The windows of the Tools menu: one at a time. */
export function ToolWindows({
  tool,
  onClose,
  ...designer
}: DesignerActions & { tool: Tool | null; onClose: () => void }) {
  if (tool === "designer") return <LabDesigner {...designer} onClose={onClose} />;
  if (tool === "labs") return <LabLibraryDialog onClose={onClose} />;
  if (tool === "scripts") return <ScriptsDialog onClose={onClose} />;
  if (tool === "plugins") return <PluginsDialog onClose={onClose} />;
  return null;
}
