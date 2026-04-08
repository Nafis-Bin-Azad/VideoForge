import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageHeader } from "./page-header";

describe("PageHeader", () => {
  it("renders title", () => {
    render(<PageHeader title="Dashboard" />);
    expect(screen.getByText("Dashboard")).toBeInTheDocument();
  });

  it("renders description when provided", () => {
    render(<PageHeader title="T" description="Some details" />);
    expect(screen.getByText("Some details")).toBeInTheDocument();
  });

  it("does not render description paragraph when omitted", () => {
    const { container } = render(<PageHeader title="T" />);
    expect(container.querySelector("p")).toBeNull();
  });

  it("renders children in action area", () => {
    render(
      <PageHeader title="T">
        <button>Click</button>
      </PageHeader>
    );
    expect(screen.getByRole("button", { name: "Click" })).toBeInTheDocument();
  });
});
