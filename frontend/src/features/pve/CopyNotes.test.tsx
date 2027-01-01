import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { CopyFacts, VmSummary } from "../../api/client";
import "../../i18n";
import { CopyNotes } from "./CopyNotes";

afterEach(() => vi.unstubAllGlobals());

const GIB = 1024 ** 3;
const source = (uuid: string) => ({ local: { uuid } as VmSummary });
const answers = (facts: CopyFacts) => {
  const asked: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      asked.push(url);
      return Promise.resolve(new Response(JSON.stringify(facts)));
    }),
  );
  return asked;
};

it("warns of the TPM and of the room missing on both sides", async () => {
  const asked = answers({ tpm: true, needed: 50 * GIB, free: 60 * GIB });
  render(
    <CopyNotes sources={[source("a"), source("b")]} there={{ name: "store", free: 99 * GIB }} />,
  );
  expect(await screen.findByText(/BitLocker/)).toBeTruthy();
  // Together they need 100 GiB.
  expect(screen.getByText(/sur cet ordinateur/)).toBeTruthy();
  expect(screen.getByText(/sur store/)).toBeTruthy();
  expect(asked).toEqual(["/api/copies/facts?vm=a", "/api/copies/facts?vm=b"]);
});

it("says nothing when nothing is missing, or when it does not pass here", async () => {
  const asked = answers({ tpm: false, needed: 5 * GIB, free: GIB });
  const { container } = render(
    <CopyNotes sources={[source("a")]} there={{ name: "store", free: 9 * GIB }} here={false} />,
  );
  await waitFor(() => expect(asked).toHaveLength(1));
  await Promise.resolve();
  expect(container.textContent).toBe("");
});

it("takes the word of another computer for its TPM alone", async () => {
  const asked = answers({ tpm: true, needed: 0, free: null });
  render(<CopyNotes sources={[source("kvm:0a1b2c3d:a")]} folder="/else where" />);
  expect(await screen.findByText(/BitLocker/)).toBeTruthy();
  expect(asked).toHaveLength(1);
  expect(asked[0]).toContain("/options");
});
