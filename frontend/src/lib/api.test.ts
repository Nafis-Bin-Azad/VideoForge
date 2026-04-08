import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("api client", () => {
  const fetchSpy = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>();

  beforeEach(() => {
    fetchSpy.mockReset();
    vi.stubGlobal("fetch", fetchSpy);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("health returns parsed json", async () => {
    fetchSpy.mockResolvedValueOnce(
      jsonResponse({ status: "ok" })
    );

    const result = await api.health();
    expect(result).toEqual({ status: "ok" });
    expect(fetchSpy).toHaveBeenCalledOnce();
    expect(fetchSpy.mock.calls[0][0]).toBe("/api/health");
  });

  it("throws on non-ok response", async () => {
    fetchSpy.mockResolvedValueOnce(
      new Response("not found", { status: 404 })
    );

    await expect(api.health()).rejects.toThrow("API Error 404");
  });

  it("trends.scan sends POST", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse({ trends: [] }));

    await api.trends.scan({ limit: 5 });

    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/trends/scan");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ limit: 5 });
  });

  it("projects.list appends status query param", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse([]));

    await api.projects.list({ status: "running" });

    expect(fetchSpy.mock.calls[0][0]).toBe("/api/projects/?status=running");
  });

  it("projects.list omits query param when no status", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse([]));

    await api.projects.list();

    expect(fetchSpy.mock.calls[0][0]).toBe("/api/projects/");
  });

  it("jobs.cancel calls correct url with POST", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse({ status: "cancelled" }));

    await api.jobs.cancel("abc-123");

    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/jobs/abc-123/cancel");
    expect(init?.method).toBe("POST");
  });

  it("pipeline.scene sends concept and scene render controls", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse({ job_id: "j1" }));

    await api.pipeline.scene({
      concept: "rooftop confession",
      resolution: "720p",
      aspect_ratio: "16:9",
      video_length: "1_min",
    });

    const body = JSON.parse(fetchSpy.mock.calls[0][1]?.body as string);
    expect(body.concept).toBe("rooftop confession");
    expect(body.resolution).toBe("720p");
    expect(body.aspect_ratio).toBe("16:9");
    expect(body.video_length).toBe("1_min");
  });

  it("setup.getLlmRoles calls correct path", async () => {
    fetchSpy.mockResolvedValueOnce(
      jsonResponse({
        roles: {},
        available_providers: [],
        all_providers: [],
        ollama_models: [],
      })
    );

    const result = await api.setup.getLlmRoles();
    expect(result.roles).toBeDefined();
    expect(fetchSpy.mock.calls[0][0]).toBe("/api/setup/llm/roles");
  });

  it("setup.updateLlmRoles sends PATCH with roles", async () => {
    fetchSpy.mockResolvedValueOnce(
      jsonResponse({ status: "ok", roles: {} })
    );

    await api.setup.updateLlmRoles({
      writer: { provider: "codex", model: "gpt-4", temperature: 0.9, max_tokens: 4096 },
    });

    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/setup/llm/roles");
    expect(init?.method).toBe("PATCH");
    const body = JSON.parse(init?.body as string);
    expect(body.roles.writer.provider).toBe("codex");
  });

  it("assets.characterPacks.upload sends POST with image paths", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse({ status: "ok" }));

    await api.assets.characterPacks.upload("Sakura", ["/img/a.png", "/img/b.png"]);

    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/assets/characters/packs/Sakura/upload");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual(["/img/a.png", "/img/b.png"]);
  });

  it("generation.wangpRelease sends POST", async () => {
    fetchSpy.mockResolvedValueOnce(jsonResponse({ freed: true }));

    await api.generation.wangpRelease();

    expect(fetchSpy.mock.calls[0][1]?.method).toBe("POST");
    expect(fetchSpy.mock.calls[0][0]).toBe("/api/generation/wangp/release");
  });
});
