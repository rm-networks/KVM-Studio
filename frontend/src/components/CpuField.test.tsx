import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import "../i18n";
import { CpuField } from "./CpuField";
import type { CpuShape } from "./cpuShape";

function Held({ start }: { start: CpuShape }) {
  const [value, setValue] = useState(start);
  return (
    <>
      <CpuField value={value} onChange={setValue} hostThreads={16} />
      <output>{`${value.vcpus}/${value.threads}`}</output>
    </>
  );
}

describe("CpuField", () => {
  it("keeps the cores when the threads change", () => {
    render(<Held start={{ vcpus: 4, threads: 1 }} />);
    fireEvent.change(screen.getByLabelText("Threads par cœur"), { target: { value: "2" } });
    expect(screen.getByRole("status").textContent).toBe("8/2");
    expect((screen.getByLabelText("Cœurs") as HTMLInputElement).value).toBe("4");
    screen.getByText("8 threads au total");
    fireEvent.change(screen.getByLabelText("Cœurs"), { target: { value: "3" } });
    expect(screen.getByRole("status").textContent).toBe("6/2");
  });

  it("shows a number of threads set elsewhere", () => {
    render(<Held start={{ vcpus: 8, threads: 4 }} />);
    expect((screen.getByLabelText("Threads par cœur") as HTMLInputElement).value).toBe("4");
    expect((screen.getByLabelText("Cœurs") as HTMLInputElement).value).toBe("2");
  });
});
