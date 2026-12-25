/** What is chosen in the drawing. */
export type Selection =
  | { kind: "network"; name: string }
  | { kind: "vm"; uuid: string }
  | { kind: "nic"; uuid: string; mac: string };

export const sameSelection = (a: Selection, b: Selection) =>
  JSON.stringify(a) === JSON.stringify(b);

/** The networks of the palette. "isolated": without this computer on it. */
export const CHOICES = ["nat", "host_only", "isolated", "routed", "bridged"] as const;
export type NetworkChoice = (typeof CHOICES)[number];

/** What a network dragged from the palette is called while it is on its way. */
export const PALETTE_TYPE = "application/x-kvm-studio-network";
