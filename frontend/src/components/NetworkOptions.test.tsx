import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { Network } from "../api/client";
import "../i18n";
import { NetworkOptions } from "./NetworkOptions";

it("says what kind of network each one is, and the card a bridged one joins", () => {
  const networks = [
    { name: "kvmnet8", kind: "nat", forward_mode: "nat", interface: null },
    { name: "kvmnet0", kind: "bridged", forward_mode: "bridge", interface: "Ethernet 2" },
    { name: "lab", kind: "other", forward_mode: "route", interface: null },
  ] as Network[];
  render(
    <select>
      <NetworkOptions networks={networks} />
    </select>,
  );
  const options = screen.getAllByRole<HTMLOptionElement>("option");
  expect(options.map((o) => o.textContent)).toEqual([
    "kvmnet8 (NAT)",
    "kvmnet0 (Pont, Ethernet 2)",
    "lab (Autre (route))",
  ]);
  expect(options.map((o) => o.value)).toEqual(["kvmnet8", "kvmnet0", "lab"]);
});
