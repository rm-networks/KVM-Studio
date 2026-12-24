import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import "../i18n";
import { ErrorMessage } from "./ErrorMessage";

const show = (code: string, detail: string) =>
  render(<ErrorMessage error={new ApiError(409, code, detail)} />);

describe("ErrorMessage", () => {
  it("shows the original message at once when ours does not give the cause", () => {
    show("pve.refused", "storage 'local' is not online");
    expect(screen.getByText("storage 'local' is not online").closest("details")).toBeNull();
  });

  it("keeps it folded when the cause is said, or when it is long", () => {
    show("vm.file_missing", "Cannot access storage file");
    expect(screen.getByText("Cannot access storage file").closest("details")).not.toBeNull();
    const long = "x".repeat(400);
    show("export.failed", long);
    expect(screen.getByText(long).closest("details")).not.toBeNull();
  });

  it("never hides an error it has no text for", () => {
    show("new.one", "what happened");
    expect(screen.getByText("what happened").closest("details")).toBeNull();
  });
});
