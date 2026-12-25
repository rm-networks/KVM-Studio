import { createContext, useContext } from "react";

export interface Step {
  /** Its text: `tutorials.<tutorial>.<name>`. */
  name: string;
  /** What it talks about, outlined in the window. */
  target: string;
  /** The step is done once this happens to its target... */
  on?: "click" | "change" | "input";
  /** ...or once there are more of these than when it began. */
  grows?: string;
}

/** One for each window that has a tutorial, in the order of Help > Tutorials. */
export const TUTORIALS = {
  designer: [
    { name: "network", target: ".lab-palette", grows: ".lab-network" },
    { name: "cable", target: ".lab-frame", grows: ".lab-cable" },
    { name: "change", target: ".lab-side", grows: ".lab-chosen" },
    { name: "check", target: ".lab-findings" },
    { name: "start", target: ".lab-bar-end" },
  ],
  labs: [
    { name: "list", target: ".lab-shared" },
    { name: "import", target: ".lab-shared .button" },
    { name: "share", target: "[data-tutorial=share]" },
  ],
  scripts: [
    { name: "example", target: "[data-tutorial=example]", on: "change" },
    { name: "language", target: "[data-tutorial=language]" },
    { name: "body", target: ".scripts-body textarea" },
    { name: "run", target: ".dialog-buttons .button-primary" },
  ],
  plugins: [
    { name: "what", target: ".plugins-folder" },
    { name: "add", target: "[data-tutorial=add]" },
    { name: "write", target: ".dialog-buttons-start .button" },
  ],
  diagnostics: [
    { name: "read", target: ".check-found" },
    { name: "disks", target: "[data-tutorial=disks]", on: "click" },
    { name: "report", target: ".dialog-buttons-start" },
  ],
} as const satisfies Record<string, readonly Step[]>;

export type TutorialId = keyof typeof TUTORIALS;
export const TUTORIAL_IDS = Object.keys(TUTORIALS) as TutorialId[];

export interface TutorialState {
  /** Whether the window that opens starts with its tutorial. */
  wanted: (id: TutorialId) => boolean;
  /** Shown: not offered again by itself. */
  shown: (id: TutorialId) => void;
}

export const TutorialContext = createContext<TutorialState>({
  wanted: () => false,
  shown: () => undefined,
});

export const useTutorials = () => useContext(TutorialContext);
