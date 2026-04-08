import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  api: {
    jobs: {
      list: vi.fn(),
      get: vi.fn(),
      cancel: vi.fn(),
      retry: vi.fn(),
    },
  },
}));

import { api } from "@/lib/api";

import JobsPage from "./page";

const mocked = vi.mocked;

describe("JobsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocked(api.jobs.list).mockResolvedValue([]);
  });

  it("renders the page header", async () => {
    render(<JobsPage />);
    expect(await screen.findByText("Job Queue")).toBeInTheDocument();
  });

  it("shows empty state when no jobs exist", async () => {
    render(<JobsPage />);
    expect(await screen.findByText(/No jobs match/i)).toBeInTheDocument();
  });
});
