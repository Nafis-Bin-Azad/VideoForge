import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBadge } from "./status-badge";

describe("StatusBadge", () => {
  it("renders formatted label for snake_case status", () => {
    render(<StatusBadge status="in_progress" />);
    expect(screen.getByText("In Progress")).toBeInTheDocument();
  });

  it("renders completed status", () => {
    render(<StatusBadge status="completed" />);
    expect(screen.getByText("Completed")).toBeInTheDocument();
  });

  it("renders failed status", () => {
    render(<StatusBadge status="failed" />);
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("handles unknown status gracefully", () => {
    render(<StatusBadge status="custom_thing" />);
    expect(screen.getByText("Custom Thing")).toBeInTheDocument();
  });

  it("trims and normalizes whitespace", () => {
    render(<StatusBadge status="  queued  " />);
    expect(screen.getByText("Queued")).toBeInTheDocument();
  });
});
