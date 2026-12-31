/** What the servers accept as the name of a snapshot. */
export const NAME = /^[A-Za-z][A-Za-z0-9_-]{1,39}$/;

export interface NewSnapshot {
  name: string;
  description: string;
  memory: boolean;
}

export const NOTHING: NewSnapshot = { name: "", description: "", memory: false };
