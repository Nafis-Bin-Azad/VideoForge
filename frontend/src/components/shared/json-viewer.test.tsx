import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { JsonViewer } from "./json-viewer";

describe("JsonViewer", () => {
  it("renders title", () => {
    render(<JsonViewer data={{ key: "value" }} title="Config" />);
    expect(screen.getByText("Config")).toBeInTheDocument();
  });

  it("starts collapsed by default", () => {
    render(<JsonViewer data={{ hello: "world" }} />);
    expect(screen.getByText("Expand")).toBeInTheDocument();
    expect(screen.queryByText('"hello"')).not.toBeInTheDocument();
  });

  it("starts expanded when defaultExpanded is true", () => {
    render(<JsonViewer data={{ hello: "world" }} defaultExpanded />);
    expect(screen.getByText("Collapse")).toBeInTheDocument();
  });

  it("toggles between expanded and collapsed", async () => {
    const user = userEvent.setup();
    render(<JsonViewer data={{ x: 1 }} />);
    expect(screen.getByText("Expand")).toBeInTheDocument();

    await user.click(screen.getByRole("button"));
    expect(screen.getByText("Collapse")).toBeInTheDocument();

    await user.click(screen.getByRole("button"));
    expect(screen.getByText("Expand")).toBeInTheDocument();
  });

  it("handles null data", () => {
    render(<JsonViewer data={null} defaultExpanded />);
    expect(screen.getByText("Collapse")).toBeInTheDocument();
  });

  it("handles string data", () => {
    render(<JsonViewer data="plain string" defaultExpanded />);
    expect(screen.getByText("Collapse")).toBeInTheDocument();
  });
});
