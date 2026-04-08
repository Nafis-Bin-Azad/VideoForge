import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    health: vi.fn(),
    generation: { wangpHealth: vi.fn() },
    jobs: { list: vi.fn() },
    projects: { list: vi.fn() },
    settings: { healthSummary: vi.fn() },
    trends: { sources: vi.fn() },
  },
}));

import { api } from "@/lib/api";

import DashboardPage from "./page";

const mocked = vi.mocked;

describe("DashboardPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocked(api.health).mockRejectedValue(new Error("offline"));
    mocked(api.generation.wangpHealth).mockRejectedValue(new Error("offline"));
    mocked(api.jobs.list).mockResolvedValue([]);
    mocked(api.projects.list).mockResolvedValue([]);
    mocked(api.settings.healthSummary).mockResolvedValue({} as Record<string, unknown>);
    mocked(api.trends.sources).mockResolvedValue({ sources: [] });
  });

  it("renders the page title", () => {
    render(<DashboardPage />);
    expect(screen.getByText("Dashboard")).toBeInTheDocument();
  });

  it("shows offline banner when health check fails", async () => {
    render(<DashboardPage />);
    expect(await screen.findByText(/Backend offline/)).toBeInTheDocument();
  });

  it("shows Start Backend button when offline", async () => {
    render(<DashboardPage />);
    expect(await screen.findByText("Start Backend")).toBeInTheDocument();
  });
});
