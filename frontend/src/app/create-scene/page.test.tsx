import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  api: {
    pipeline: {
      scene: vi.fn(),
      status: vi.fn(),
    },
    assets: {
      characters: {
        mentions: vi.fn(),
      },
    },
    setup: {
      sceneEngineStatus: vi.fn(),
    },
  },
}));

import { api } from "@/lib/api";

import CreateScenePage from "./page";

describe("CreateScenePage", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.clearAllMocks();
    vi.mocked(api.setup.sceneEngineStatus).mockResolvedValue({
      codex: { status: "ok" },
      generation_engine: { status: { status: "running" } },
      image_model: { configured: "z_image_control2_1" },
      video_model: { configured: "ltx2_22B_distilled_gguf_q8_0" },
      wangp_models: {
        image_models: [{ model_type: "z_image_control2_1", installed: true }],
        video_models: [{ model_type: "ltx2_22B_distilled_gguf_q8_0", installed: true }],
      },
    });
    vi.mocked(api.assets.characters.mentions).mockResolvedValue({
      items: [
        {
          character_id: "builtin-aiko",
          name: "Aiko Hoshina",
          description: "Energetic schoolgirl lead",
          mention_handle: "aiko-hoshina",
          mention_token: "@aiko-hoshina",
          ready_for_mentions: true,
          training_status: "ready",
          is_builtin: true,
          avatar_path: "",
        },
      ],
    });
  });

  it("renders the page heading and concept input", async () => {
    render(<CreateScenePage />);
    expect(await screen.findByText("Create Scene")).toBeInTheDocument();
    expect(await screen.findByPlaceholderText(/describe the scene you want/i)).toBeInTheDocument();
  });

  it("renders the new selectors and not the legacy quality preset", async () => {
    render(<CreateScenePage />);
    expect(await screen.findByText("Resolution")).toBeInTheDocument();
    expect(await screen.findByText("Aspect ratio")).toBeInTheDocument();
    expect(await screen.findByText("Video length")).toBeInTheDocument();
    expect(screen.queryByText(/quality preset/i)).not.toBeInTheDocument();
  });

  it("restores a saved job without auto-polling or showing a live spinner", async () => {
    window.localStorage.setItem(
      "video-forge:create-scene:workspace:v1",
      JSON.stringify({
        concept: "A tense reunion in a ramen shop",
        directorNotes: "",
        roughDialogue: '"I did not think you would come."',
        resolution: "720p",
        aspectRatio: "16:9",
        videoLength: "1_min",
        running: true,
        jobId: "job-123",
        status: "running",
        currentStage: "video_generation",
        progress: 0.52,
        stages: [
          {
            stage: "scene_planning",
            status: "completed",
            outputs: {
              summary: "Scene bible drafted.",
              target_duration_seconds: 60,
            },
          },
        ],
      }),
    );

    render(<CreateScenePage />);

    expect(await screen.findByDisplayValue("A tense reunion in a ramen shop")).toBeInTheDocument();
    expect(await screen.findByText("Pipeline Progress")).toBeInTheDocument();
    expect(await screen.findByText("Job ID: job-123")).toBeInTheDocument();
    expect(await screen.findByText("Resume Monitoring")).toBeInTheDocument();

    await waitFor(() => {
      expect(api.pipeline.status).not.toHaveBeenCalled();
    });
  });

  it("shows the multi-clip notice for long videos", async () => {
    window.localStorage.setItem(
      "video-forge:create-scene:workspace:v1",
      JSON.stringify({ videoLength: "5_min" }),
    );

    render(<CreateScenePage />);
    expect(await screen.findByText(/multiple story-driven clips/i)).toBeInTheDocument();
  });
});
