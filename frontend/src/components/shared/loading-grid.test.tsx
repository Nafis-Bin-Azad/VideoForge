import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { LoadingGrid } from "./loading-grid";

describe("LoadingGrid", () => {
  it("renders default count of 6 skeleton cards", () => {
    const { container } = render(<LoadingGrid />);
    const cards = container.querySelectorAll("[data-slot='card']");
    expect(cards).toHaveLength(6);
  });

  it("renders custom count", () => {
    const { container } = render(<LoadingGrid count={3} />);
    const cards = container.querySelectorAll("[data-slot='card']");
    expect(cards).toHaveLength(3);
  });

  it("sets grid columns via style", () => {
    const { container } = render(<LoadingGrid columns={4} />);
    const grid = container.firstElementChild as HTMLElement;
    expect(grid.style.gridTemplateColumns).toContain("repeat(4");
  });
});
