import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "./empty-state";

describe("EmptyState", () => {
  it("renders title and description", () => {
    render(
      <EmptyState
        icon={<span data-testid="icon">I</span>}
        title="No items"
        description="Create one to get started"
      />
    );
    expect(screen.getByText("No items")).toBeInTheDocument();
    expect(screen.getByText("Create one to get started")).toBeInTheDocument();
    expect(screen.getByTestId("icon")).toBeInTheDocument();
  });

  it("renders action when provided", () => {
    render(
      <EmptyState
        icon={<span>I</span>}
        title="Empty"
        description="Desc"
        action={<button>Add</button>}
      />
    );
    expect(screen.getByRole("button", { name: "Add" })).toBeInTheDocument();
  });

  it("does not render action area when omitted", () => {
    const { container } = render(
      <EmptyState icon={<span>I</span>} title="Empty" description="Desc" />
    );
    expect(container.querySelectorAll("button")).toHaveLength(0);
  });
});
