const API_BASE = "/api";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...options?.headers },
    ...options,
  });
  if (!res.ok) {
    const error = await res.text();
    throw new Error(`API Error ${res.status}: ${error}`);
  }
  return res.json();
}

export const api = {
  health: () => request<{ status: string }>("/health"),

  trends: {
    scan: (params?: Record<string, unknown>) =>
      request("/trends/scan", { method: "POST", body: JSON.stringify(params || {}) }),
    sources: () => request<{ sources: string[] }>("/trends/sources"),
    storyConcept: (params?: { max_trends?: number; regions?: string[] }) =>
      request<import("./types").StoryConceptResponse>("/trends/story-concept", {
        method: "POST",
        body: JSON.stringify(params || {}),
      }),
    researchTopic: (topic: string, maxResults = 10) =>
      request<import("./types").TrendResearchResponse>("/trends/research-topic", {
        method: "POST",
        body: JSON.stringify({ topic, max_results: maxResults }),
      }),
    generateStory: (params: { topic: string; context?: string; summary?: string; mood?: string }) =>
      request<import("./types").GeneratedStory>("/trends/generate-story", {
        method: "POST",
        body: JSON.stringify(params),
      }),
    trendToVideo: (params: {
      topic: string; context?: string; concept?: string;
      director_notes?: string; premise?: string; mood?: string; location_hint?: string;
      video_length?: string; resolution?: string; aspect_ratio?: string;
    }) =>
      request<import("./types").TrendToVideoResponse>("/trends/trend-to-video", {
        method: "POST",
        body: JSON.stringify(params),
      }),
    autoMode: {
      get: () => request<import("./types").AutoModeState>("/trends/auto-mode"),
      set: (config: { enabled: boolean; interval_minutes?: number; max_videos_per_run?: number }) =>
        request<import("./types").AutoModeState>("/trends/auto-mode", {
          method: "POST",
          body: JSON.stringify(config),
        }),
      logs: () => request<{ logs: string[] }>("/trends/auto-mode/logs"),
    },
  },

  research: {
    topic: (query: string) =>
      request("/research/topic", {
        method: "POST",
        body: JSON.stringify({ query }),
      }),
  },

  ideas: {
    generate: (params: Record<string, unknown>) =>
      request("/ideas/generate", { method: "POST", body: JSON.stringify(params) }),
  },

  projects: {
    list: (params?: { status?: string }) => {
      const qs =
        params?.status != null && params.status !== ""
          ? `?status=${encodeURIComponent(params.status)}`
          : "";
      return request(`/projects/${qs}`);
    },
    get: (id: string) => request(`/projects/${id}`),
    create: (data: Record<string, unknown>) =>
      request("/projects/", { method: "POST", body: JSON.stringify(data) }),
    patch: (id: string, data: Record<string, unknown>) =>
      request(`/projects/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
    delete: (id: string) => request(`/projects/${id}`, { method: "DELETE" }),
    render: (id: string) =>
      request(`/projects/${id}/render`, { method: "POST" }),
  },

  jobs: {
    list: (params?: Record<string, string>) => {
      const qs = params ? "?" + new URLSearchParams(params).toString() : "";
      return request(`/jobs/${qs}`);
    },
    create: (data: Record<string, unknown>) =>
      request("/jobs/", { method: "POST", body: JSON.stringify(data) }),
    get: (id: string) => request(`/jobs/${id}`),
    update: (id: string, data: Record<string, unknown>) =>
      request(`/jobs/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
    cancel: (id: string) => request(`/jobs/${id}/cancel`, { method: "POST" }),
    retry: (id: string) => request(`/jobs/${id}/retry`, { method: "POST" }),
    delete: (id: string) => request(`/jobs/${id}`, { method: "DELETE" }),
  },

  assets: {
    characters: {
      list: () => request("/assets/characters"),
      builtins: () => request("/assets/characters/builtins"),
      mentions: (query = "", limit = 12) =>
        request<{ items: unknown[] }>(
          `/assets/characters/mentions?q=${encodeURIComponent(query)}&limit=${limit}`
        ),
      trainingStatus: (id: string) => request(`/assets/characters/${id}/training-status`),
      createFromFactory: (data: Record<string, unknown>) =>
        request("/assets/characters/factory", { method: "POST", body: JSON.stringify(data) }),
      get: (id: string) => request(`/assets/characters/${id}`),
      create: (data: Record<string, unknown>) =>
        request("/assets/characters", { method: "POST", body: JSON.stringify(data) }),
      update: (id: string, data: Record<string, unknown>) =>
        request(`/assets/characters/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
      delete: (id: string) => request(`/assets/characters/${id}`, { method: "DELETE" }),
      uploadImage: (id: string, formData: FormData) =>
        fetch(`${API_BASE}/assets/characters/${id}/images`, { method: "POST", body: formData })
          .then(async (res) => {
            if (!res.ok) throw new Error(`API Error ${res.status}: ${await res.text()}`);
            return res.json();
          }),
      deleteImage: (id: string, imageIndex: number) =>
        request(`/assets/characters/${id}/images/${imageIndex}`, { method: "DELETE" }),
      setLtxAnchor: (id: string, imageIndex: number) =>
        request(`/assets/characters/${id}/ltx-anchor?image_index=${imageIndex}`, { method: "POST" }),
    },
    characterPacks: {
      list: () => request("/assets/characters/packs"),
      get: (name: string) => request(`/assets/characters/packs/${encodeURIComponent(name)}`),
      upload: (name: string, imagePaths: string[]) =>
        request(`/assets/characters/packs/${encodeURIComponent(name)}/upload`, {
          method: "POST", body: JSON.stringify(imagePaths),
        }),
      registerLora: (name: string, loraPath: string) =>
        request(`/assets/characters/packs/${encodeURIComponent(name)}/lora?lora_path=${encodeURIComponent(loraPath)}`, {
          method: "POST",
        }),
    },
    styles: {
      list: () => request("/assets/styles"),
      get: (id: string) => request(`/assets/styles/${id}`),
      create: (data: Record<string, unknown>) =>
        request("/assets/styles", { method: "POST", body: JSON.stringify(data) }),
    },
    loras: {
      list: () => request("/assets/loras"),
      scan: (folder?: string) =>
        request("/assets/loras/scan", { method: "POST", body: JSON.stringify({ folder }) }),
    },
    backgrounds: {
      list: (q = "", tag = "") =>
        request<unknown[]>(`/assets/backgrounds?q=${encodeURIComponent(q)}&tag=${encodeURIComponent(tag)}`),
      get: (id: string) => request(`/assets/backgrounds/${id}`),
      create: (data: Record<string, unknown>) =>
        request("/assets/backgrounds", { method: "POST", body: JSON.stringify(data) }),
      update: (id: string, data: Record<string, unknown>) =>
        request(`/assets/backgrounds/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
      delete: (id: string) => request(`/assets/backgrounds/${id}`, { method: "DELETE" }),
      addVariant: (id: string, variant: Record<string, unknown>) =>
        request(`/assets/backgrounds/${id}/variants`, { method: "POST", body: JSON.stringify(variant) }),
    },
    voices: {
      list: () => request<unknown[]>("/assets/voices"),
      get: (id: string) => request(`/assets/voices/${id}`),
      create: (data: Record<string, unknown>) =>
        request("/assets/voices", { method: "POST", body: JSON.stringify(data) }),
      update: (id: string, data: Record<string, unknown>) =>
        request(`/assets/voices/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
      delete: (id: string) => request(`/assets/voices/${id}`, { method: "DELETE" }),
      linkCharacter: (voiceId: string, characterId: string) =>
        request(`/assets/voices/${voiceId}/link/${characterId}`, { method: "POST" }),
      forCharacter: (characterId: string) =>
        request<unknown[]>(`/assets/characters/${characterId}/voices`),
    },
    props: {
      list: (q = "", tag = "") =>
        request<unknown[]>(`/assets/props?q=${encodeURIComponent(q)}&tag=${encodeURIComponent(tag)}`),
      get: (id: string) => request(`/assets/props/${id}`),
      create: (data: Record<string, unknown>) =>
        request("/assets/props", { method: "POST", body: JSON.stringify(data) }),
      update: (id: string, data: Record<string, unknown>) =>
        request(`/assets/props/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
      delete: (id: string) => request(`/assets/props/${id}`, { method: "DELETE" }),
    },
    registry: {
      validate: () => request<Record<string, unknown>>("/assets/registry/validate"),
      resolve: (text: string) =>
        request("/assets/registry/resolve", { method: "POST", body: JSON.stringify({ text }) }),
      parseTokens: (text: string) =>
        request("/assets/tokens/parse", { method: "POST", body: JSON.stringify({ text }) }),
    },
  },

  generation: {
    image: (params: Record<string, unknown>) =>
      request("/generation/image", { method: "POST", body: JSON.stringify(params) }),
    video: (params: Record<string, unknown>) =>
      request("/generation/video", { method: "POST", body: JSON.stringify(params) }),
    wangpHealth: () => request("/generation/wangp/health"),
    wangpStatus: () => request("/generation/wangp/status"),
    wangpRelease: () => request("/generation/wangp/release", { method: "POST" }),
  },

  pipeline: {
    run: (params: Record<string, unknown>) =>
      request("/pipeline/run", { method: "POST", body: JSON.stringify(params) }),
    scene: (params: {
      concept: string;
      resolution?: string;
      aspect_ratio?: string;
      video_length?: string;
      backend?: string;
      style?: "realistic" | "animation";
      character_mentions?: string[];
      director_notes?: string;
      scene_mode?: string;
      premise?: string;
      rough_dialogue?: string;
      mood?: string;
      location_hint?: string;
      character_ids?: string[];
      character_names?: string[];
      validation_mode?: string;
      scene_builder?: Record<string, unknown>;
    }) =>
      request("/pipeline/scene", { method: "POST", body: JSON.stringify(params) }),
    status: (jobId: string) => request(`/pipeline/status/${jobId}`),
    running: () => request("/pipeline/running"),
    hardware: () => request<Record<string, unknown>>("/pipeline/hardware"),
    profiles: () => request<Record<string, unknown>>("/pipeline/profiles"),
    cancel: (jobId: string) =>
      request<{ cancelled: boolean; job_id: string }>(`/pipeline/cancel/${encodeURIComponent(jobId)}`, {
        method: "POST",
      }),
    projects: () =>
      request<{ projects: import("./types").ProjectSummary[] }>("/pipeline/projects"),
    projectDetail: (jobId: string) =>
      request<import("./types").ProjectDetail>(`/pipeline/projects/${encodeURIComponent(jobId)}`),
    /** Local dev: paths + whether a streamable final/clip video exists. */
    outputInfo: async (jobId: string) => {
      const res = await fetch(`${API_BASE}/pipeline/output-info/${encodeURIComponent(jobId)}`);
      if (!res.ok) return null;
      return res.json() as Promise<{
        job_id: string;
        manifest_path: string;
        pipeline_root: string;
        final_folder: string;
        final_video_path: string | null;
        has_final_video: boolean;
        stream_url: string | null;
      }>;
    },
    /** Localhost only: opens File Explorer / Finder on the output folder or selects the file. */
    revealOutput: async (jobId: string) => {
      const res = await fetch(`${API_BASE}/pipeline/reveal-output/${encodeURIComponent(jobId)}`, {
        method: "POST",
      });
      if (!res.ok) {
        const t = await res.text();
        throw new Error(t || `HTTP ${res.status}`);
      }
      return res.json() as Promise<{ ok: boolean; opened: string }>;
    },
    reviewArtifact: (jobId: string, artifactPath: string, action: "approve" | "reject") =>
      request<{ ok: boolean; artifact_path: string; action: string }>(
        `/pipeline/projects/${encodeURIComponent(jobId)}/review`,
        { method: "POST", body: JSON.stringify({ artifact_path: artifactPath, action }) },
      ),
    regenerateStage: (jobId: string, stage: "still_generation" | "video_generation" | "muxing") =>
      request<{ ok: boolean; new_job_id: string; stage: string; source_job_id: string }>(
        `/pipeline/projects/${encodeURIComponent(jobId)}/regenerate-stage`,
        { method: "POST", body: JSON.stringify({ stage }) },
      ),
  },

  reports: {
    generate: (params: Record<string, unknown>) =>
      request("/reports/generate", { method: "POST", body: JSON.stringify(params) }),
    morning: (date?: string) => request(`/reports/morning${date ? `?date=${date}` : ""}`),
  },

  settings: {
    get: () => request<Record<string, unknown>>("/settings/"),
    profiles: () => request("/settings/profiles"),
    providers: () => request("/settings/providers"),
    workflows: () => request<{ templates: string[] }>("/settings/workflows"),
    workflow: (name: string) =>
      request<Record<string, unknown>>(
        `/settings/workflows/${encodeURIComponent(name)}`
      ),
    healthSummary: () => request<Record<string, unknown>>("/settings/health-summary"),
  },

  setup: {
    dependencies: () => request<Record<string, unknown>>("/setup/dependencies"),
    dependency: (name: string) => request<Record<string, unknown>>(`/setup/dependencies/${name}`),

    saveApiKey: (keyName: string, value: string) =>
      request("/setup/api-key", {
        method: "POST",
        body: JSON.stringify({ key_name: keyName, value }),
      }),
    deleteApiKey: (keyName: string) =>
      request(`/setup/api-key/${keyName}`, { method: "DELETE" }),
    listApiKeys: () => request<Record<string, unknown>>("/setup/api-keys"),

    codexAuth: () => request("/setup/codex-auth", { method: "POST" }),
    codexStatus: () => request<Record<string, unknown>>("/setup/codex-status"),

    wangpSetPath: (path: string) =>
      request("/setup/wangp/set-path", {
        method: "POST",
        body: JSON.stringify({ path }),
      }),
    wangpDetect: () => request("/setup/wangp/detect", { method: "POST" }),
    wangpBoot: () => request("/setup/wangp/boot", { method: "POST" }),
    wangpStop: () => request("/setup/wangp/stop", { method: "POST" }),
    wangpStatus: () => request<Record<string, unknown>>("/setup/wangp/status"),
    wangpModels: (forceRefresh = false) =>
      request<Record<string, unknown>>(`/setup/wangp/models${forceRefresh ? "?force_refresh=true" : ""}`),
    wangpSelectModels: (params: { image_model_type?: string; video_model_type?: string }) =>
      request("/setup/wangp/models/select", {
        method: "POST",
        body: JSON.stringify(params),
      }),

    ffmpegStatus: () => request<Record<string, unknown>>("/setup/ffmpeg/status"),
    sceneEngineStatus: () => request<Record<string, unknown>>("/setup/scene-engine/status"),
    bootstrapSceneEngine: (overwrite = false) =>
      request("/setup/scene-engine/bootstrap", {
        method: "POST",
        body: JSON.stringify({ overwrite }),
      }),

    promptReview: (text: string, inputType?: string) =>
      request("/setup/prompt/review", {
        method: "POST",
        body: JSON.stringify({ text, input_type: inputType || "prompt" }),
      }),
    promptImprove: (text: string, inputType?: string) =>
      request("/setup/prompt/improve", {
        method: "POST",
        body: JSON.stringify({ text, input_type: inputType || "prompt" }),
      }),

    updateSettings: (updates: Record<string, unknown>) =>
      request("/setup/settings", {
        method: "PATCH",
        body: JSON.stringify({ updates }),
      }),
    getWritableSettings: () => request<Record<string, unknown>>("/setup/settings/writable"),

    llmProviders: () => request<Record<string, unknown>>("/setup/llm/providers"),
    llmReinit: () => request("/setup/llm/reinit", { method: "POST" }),
    getLlmRoles: () => request<{
      roles: Record<string, { provider: string; model: string; temperature: number; max_tokens: number; provider_available: boolean }>;
      available_providers: string[];
      all_providers: string[];
      provider_defaults: Record<string, string>;
      provider_models: Record<string, Array<{
        id: string;
        label: string;
        description?: string;
        tier?: string;
        recommended?: boolean;
        latest?: boolean;
        legacy?: boolean;
        installed?: boolean;
      }>>;
    }>("/setup/llm/roles"),
    updateLlmRoles: (roles: Record<string, { provider: string; model: string; temperature: number; max_tokens: number }>) =>
      request<{ status: string; roles: Record<string, { provider: string; model: string }> }>("/setup/llm/roles", {
        method: "PATCH",
        body: JSON.stringify({ roles }),
      }),
  },
};
