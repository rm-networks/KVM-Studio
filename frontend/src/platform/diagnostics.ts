/** What opens Help > Diagnostics from an error; none for a sharing account. */
let opener: (() => void) | null = null;

export function setDiagnosticsOpener(open: (() => void) | null): void {
  opener = open;
}

/** Errors of this computer, or that nobody expected: the others say what to do. */
const HELPED = /^(host|internal|http|libvirt)\./;

export function diagnosticsFor(code: string): (() => void) | null {
  return HELPED.test(code) ? opener : null;
}
