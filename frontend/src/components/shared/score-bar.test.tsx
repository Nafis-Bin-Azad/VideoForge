import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ScoreBar } from "./score-bar";

describe("ScoreBar", () => {
  it("renders label and formatted value", () => {
    render(<ScoreBar label="Quality" value={7.3} />);
    expect(screen.getByText("Quality")).toBeInTheDocument();
    expect(screen.getByText("7.3")).toBeInTheDocument();
  });

  it("clamps value above max to max", () => {
    render(<ScoreBar label="X" value={15} maxValue={10} />);
    expect(screen.getByText("10.0")).toBeInTheDocument();
  });

  it("clamps value below zero to zero", () => {
    render(<ScoreBar label="X" value={-5} />);
    expect(screen.getByText("0.0")).toBeInTheDocument();
  });

  it("computes bar width as percentage of max", () => {
    const { container } = render(<ScoreBar label="X" value={5} maxValue={10} />);
    const bar = container.querySelector("[style]");
    expect(bar).toHaveStyle({ width: "50%" });
  });

  it("handles maxValue of zero without NaN", () => {
    const { container } = render(<ScoreBar label="X" value={5} maxValue={0} />);
    const bar = container.querySelector("[style]");
    expect(bar).toHaveStyle({ width: "0%" });
  });
});
