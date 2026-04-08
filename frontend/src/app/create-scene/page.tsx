"use client";

import {
  AlertCircle, Check, ChevronDown, ChevronRight, Circle,
  Clapperboard, Copy, ExternalLink, Film, FolderOpen, Globe, Image as ImageIcon,
  Layers, Loader2, Play, RefreshCw, RotateCcw, ScrollText, Sparkles, Square, Timer, TrendingUp, UserRound, Video, Wifi, WifiOff,
} from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { ImageGallery, PageHeader, StatusBadge, VideoPreview } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import type { CharacterMention, JobDetail, JobStageResult, StoryConceptResponse, TokenResolveResult } from "@/lib/types";

// ─── constants ──────────────────────────────────────────────────────────────

const STORAGE_KEYS = ["video-forge:create-scene:workspace:v2", "video-forge:create-scene:workspace:v1"] as const;
const SAVE_KEY = STORAGE_KEYS[0];
const ACTIVE = new Set(["queued", "running", "retrying", "waiting_for_backend"]);
const EXAMPLES = [
  "A quiet school rooftop confession at sunset with wind, distant traffic, and one fragile line of dialogue.",
  "A ramen shop reunion where the camera slowly pushes in as two old friends realize the city changed them.",
  "A moonlit alley chase with neon reflections, breathless footsteps, and one moment of stillness before the turn.",
];

const STAGE_ICONS: Record<string, React.ReactNode> = {
  scene_planning: <Layers className="size-3.5" />,
  still_generation: <ImageIcon className="size-3.5" />,
  video_generation: <Film className="size-3.5" />,
  muxing: <Clapperboard className="size-3.5" />,
  finalization: <Check className="size-3.5" />,
  scene_expansion: <Sparkles className="size-3.5" />,
  character_generation: <UserRound className="size-3.5" />,
  prompt_compilation: <Layers className="size-3.5" />,
  video_verification: <Check className="size-3.5" />,
  subtitle_generation: <Film className="size-3.5" />,
  qc: <Check className="size-3.5" />,
};

// ─── types ───────────────────────────────────────────────────────────────────

type SceneStatus = Record<string, unknown>;
type GalleryItem = { src: string; alt: string; caption?: string };

type PipelineOutputInfo = {
  job_id: string;
  manifest_path: string;
  pipeline_root: string;
  final_folder: string;
  final_video_path: string | null;
  has_final_video: boolean;
  stream_url: string | null;
};

interface LlmGeneration {
  id: string;
  role: string;
  model: string;
  provider: string;
  systemPrompt: string;
  inputMessages: Array<{ role: string; content: string }>;
  output: string;
  fallbackUsed: boolean;
  usage: Record<string, number>;
  ts: number;
}

interface WsEvent {
  type: string;
  job_id: string;
  data: Record<string, unknown>;
}

interface LogEntry {
  ts: number;
  type: string;
  stage: string;
  detail: string;
}

interface StepState {
  id: string;
  label: string;
  status: string;
  done: boolean;
  failed: boolean;
  active: boolean;
}

// ─── helpers ─────────────────────────────────────────────────────────────────

function label(stage?: string | null) {
  return (stage ?? "not_started").replace(/_/g, " ").replace(/\b\w/g, (m) => m.toUpperCase());
}

function fileName(path: string) {
  return path.split(/[\\/]/).pop() ?? path;
}

function artifactUrl(jobId: string, path: string) {
  return `/api/pipeline/artifact/${encodeURIComponent(jobId)}/${encodeURIComponent(fileName(path))}`;
}

function readWorkspace() {
  for (const key of STORAGE_KEYS) {
    const raw = window.localStorage.getItem(key);
    if (!raw) continue;
    try {
      return JSON.parse(raw) as Record<string, unknown>;
    } catch {}
  }
  return null;
}

function latest<T>(stages: JobStageResult[], key: string): T | null {
  for (let i = stages.length - 1; i >= 0; i -= 1) {
    const outputs = stages[i]?.outputs as Record<string, unknown> | undefined;
    if (outputs && key in outputs) return outputs[key] as T;
  }
  return null;
}

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const mins = Math.floor(seconds / 60);
  const secs = (seconds % 60).toFixed(0).padStart(2, "0");
  return `${mins}m ${secs}s`;
}

function collectArtifacts(jobId: string, stages: JobStageResult[]) {
  const make = () => new Map<string, GalleryItem>();
  const refs = make();
  const locs = make();
  const anchors = make();
  const frames = make();
  const clips = new Map<string, { src: string; caption: string }>();
  const finals = new Map<string, { src: string; caption: string }>();
  const addImage = (bucket: Map<string, GalleryItem>, path: string, caption: string) => {
    const key = fileName(path);
    if (!key || bucket.has(key)) return;
    bucket.set(key, { src: artifactUrl(jobId, path), alt: caption, caption });
  };
  const addVideo = (map: Map<string, { src: string; caption: string }>, path: string, caption: string) => {
    const key = fileName(path);
    if (!key || map.has(key)) return;
    map.set(key, { src: artifactUrl(jobId, path), caption });
  };

  for (const stage of stages) {
    const outputs = (stage.outputs ?? {}) as Record<string, unknown>;
    for (const artifact of Array.isArray(outputs.artifacts) ? outputs.artifacts as Array<Record<string, unknown>> : []) {
      const path = String(artifact.path ?? "");
      const role = String(artifact.role ?? artifact.name ?? "artifact");
      const type = String(artifact.type ?? "");
      if (type === "character_still") addImage(refs, path, role);
      if (type === "location_pack") addImage(locs, path, role);
      if (type === "scene_keyframe") addImage(anchors, path, role);
      if (type === "continuation_frame") addImage(frames, path, role);
      if (type === "video_segment") addVideo(clips, path, role);
    }
    for (const [name, paths] of Object.entries((outputs.character_reference_map as Record<string, unknown>) ?? {})) {
      for (const path of Array.isArray(paths) ? paths : []) addImage(refs, String(path), `${name} reference`);
    }
    for (const [name, path] of Object.entries((outputs.location_pack as Record<string, unknown>) ?? {})) {
      addImage(locs, String(path), `Location ${name.replace(/_/g, " ")}`);
    }
    for (const [name, path] of Object.entries((outputs.image_outputs as Record<string, unknown>) ?? {})) {
      addImage(anchors, String(path), `${name} anchor`);
    }
    for (const [name, path] of Object.entries((outputs.last_frame_paths as Record<string, unknown>) ?? {})) {
      addImage(frames, String(path), `${name} continuation frame`);
    }
    for (const [name, path] of Object.entries((outputs.video_outputs as Record<string, unknown>) ?? {})) {
      addVideo(clips, String(path), `${name} story clip`);
    }
    const fo = outputs.final_output;
    if (typeof fo === "string" && fo.trim()) {
      addVideo(finals, fo.trim(), "Final assembled scene");
    }
  }

  return {
    refs: [...refs.values()],
    locs: [...locs.values()],
    anchors: [...anchors.values()],
    frames: [...frames.values()],
    clips: [...clips.values()],
    finals: [...finals.values()],
  };
}

/** Expected single-scene pipeline steps (backend executor order). */
function pipelineStepPlan(videoLength: string) {
  if (videoLength === "20_sec") {
    return [
      { id: "scene_planning", label: "Plan scene & prompts" },
      { id: "still_generation", label: "Generate anchor still" },
      { id: "video_generation", label: "Generate LTX clip" },
      { id: "muxing", label: "Assemble / mux" },
      { id: "finalization", label: "Finalize & save" },
    ];
  }
  return [
    { id: "scene_planning", label: "Scene planning" },
    { id: "scene_expansion", label: "Scene expansion" },
    { id: "character_generation", label: "Character references" },
    { id: "prompt_compilation", label: "Prompt compilation" },
    { id: "still_generation", label: "Still generation" },
    { id: "video_generation", label: "Video generation" },
    { id: "video_verification", label: "Video verification" },
    { id: "subtitle_generation", label: "Subtitles" },
    { id: "muxing", label: "Muxing" },
    { id: "qc", label: "QC" },
    { id: "finalization", label: "Finalization" },
  ];
}

function wsBaseUrl(): string {
  if (typeof window === "undefined") return "";
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  // Use the actual backend URL from the environment so this works in all environments.
  const backendHost =
    process.env.NEXT_PUBLIC_API_URL
      ? new URL(process.env.NEXT_PUBLIC_API_URL).host
      : window.location.hostname === "localhost"
        ? "127.0.0.1:8003"
        : `${window.location.hostname}:8003`;
  return `${proto}//${backendHost}`;
}

// ─── sub-components ───────────────────────────────────────────────────────────

function StageStatusDot({ step }: { step: StepState }) {
  if (step.done) {
    return (
      <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-emerald-500/20 ring-1 ring-emerald-500/40">
        <Check className="size-3.5 text-emerald-400" />
      </div>
    );
  }
  if (step.failed) {
    return (
      <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-red-500/20 ring-1 ring-red-500/40">
        <AlertCircle className="size-3.5 text-red-400" />
      </div>
    );
  }
  if (step.active) {
    return (
      <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/20 ring-1 ring-primary/40">
        <Loader2 className="size-3.5 text-primary animate-spin" />
      </div>
    );
  }
  return (
    <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-muted/30 ring-1 ring-border/20">
      <Circle className="size-3 text-muted-foreground/30" />
    </div>
  );
}

interface StageRowProps {
  step: StepState;
  stages: JobStageResult[];
  jobId: string;
  clipPlan: Array<Record<string, unknown>>;
  concept: string;
  liveDetail: string | null;
  finalOutput: string | null;
  isLast: boolean;
  latestLlmGen: LlmGeneration | null;
  videoProgressPct: number;
}

function StageRow({ step, stages, jobId, clipPlan, concept, liveDetail, finalOutput, isLast, latestLlmGen, videoProgressPct }: StageRowProps) {
  const [expanded, setExpanded] = useState(false);
  const shouldShowDetails = step.done || step.failed || step.active;
  const stageResult = stages.find((s) => s.stage === step.id);
  const outputs = (stageResult?.outputs ?? {}) as Record<string, unknown>;
  const stageError = stageResult?.error;
  const duration = stageResult?.duration_seconds ? formatDuration(stageResult.duration_seconds) : null;
  const icon = STAGE_ICONS[step.id] ?? <Circle className="size-3.5" />;

  // ── input text per stage
  let inputText = "";
  if (step.id === "scene_planning") inputText = concept;
  else if (step.id === "still_generation") inputText = String(clipPlan[0]?.image_prompt ?? "");
  else if (step.id === "video_generation") inputText = String(clipPlan[0]?.prompt ?? "");

  // ── output images
  const outputImages = useMemo(() => {
    const imageMap = (outputs.image_outputs ?? {}) as Record<string, unknown>;
    return Object.values(imageMap)
      .map((p, i) => ({ src: artifactUrl(jobId, String(p)), alt: `Still ${i + 1}`, caption: `Still ${i + 1}` }));
  }, [outputs.image_outputs, jobId]);

  // ── output videos  (clip_id → path map)
  const outputVideos = useMemo(() => {
    const videoMap = (outputs.video_outputs ?? {}) as Record<string, unknown>;
    return Object.entries(videoMap)
      .map(([clipId, p]) => ({ src: artifactUrl(jobId, String(p)), caption: clipId }));
  }, [outputs.video_outputs, jobId]);

  // ── scene_planning output summary
  const planSummary = (() => {
    if (step.id !== "scene_planning") return null;
    const specs = (outputs.render_specs ?? {}) as Record<string, unknown>;
    const clipsPlanned = outputs.clips_planned as number | undefined;
    const summary = outputs.summary as string | undefined;
    const parts: string[] = [];
    if (specs.width && specs.height) parts.push(`${specs.width}×${specs.height}`);
    if (specs.fps) parts.push(`${specs.fps}fps`);
    if (clipsPlanned) parts.push(`${clipsPlanned} clip${clipsPlanned > 1 ? "s" : ""}`);
    if (summary) parts.push(summary);
    return parts.join(" · ") || null;
  })();

  // Clip plan snippets for still/video stages
  const allImagePrompts = clipPlan.map((c) => String(c.image_prompt ?? "")).filter(Boolean);
  const allVideoPrompts = clipPlan.map((c) => String(c.prompt ?? "")).filter(Boolean);

  const showExpander = shouldShowDetails && (
    inputText || outputImages.length > 0 || outputVideos.length > 0 || planSummary || stageError
  );

  return (
    <div className="flex gap-3">
      {/* Left: connector line + dot */}
      <div className="flex flex-col items-center">
        <StageStatusDot step={step} />
        {!isLast && (
          <div className={cn(
            "mt-1 w-px flex-1 min-h-4",
            step.done ? "bg-emerald-500/30" : "bg-border/30"
          )} />
        )}
      </div>

      {/* Right: stage card */}
      <div className={cn(
        "flex-1 min-w-0 rounded-xl border mb-2 transition-all",
        step.active ? "border-primary/40 bg-primary/5 shadow-sm" :
        step.done ? "border-border/50 bg-card" :
        step.failed ? "border-red-500/40 bg-red-500/5" :
        "border-border/20 bg-card/50 opacity-60"
      )}>
        {/* Stage header */}
        <div
          className={cn(
            "flex items-center gap-3 px-4 py-3",
            showExpander ? "cursor-pointer hover:bg-muted/20 transition-colors rounded-xl" : ""
          )}
          onClick={() => showExpander && setExpanded((e) => !e)}
        >
          <span className={cn(
            "shrink-0",
            step.done ? "text-emerald-400" :
            step.active ? "text-primary" :
            step.failed ? "text-red-400" :
            "text-muted-foreground/30"
          )}>
            {icon}
          </span>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className={cn(
                "text-sm font-semibold",
                step.done ? "text-foreground" :
                step.active ? "text-primary" :
                step.failed ? "text-red-400" :
                "text-muted-foreground/50"
              )}>
                {step.label}
              </span>
              {duration && (
                <span className="flex items-center gap-1 text-xs text-muted-foreground">
                  <Timer className="size-3" />{duration}
                </span>
              )}
              {step.active && (
                <Badge variant="outline" className="text-xs border-primary/30 text-primary animate-pulse">
                  Running
                </Badge>
              )}
              {step.failed && <Badge variant="destructive" className="text-xs">Failed</Badge>}
            </div>
            {step.active && liveDetail && (
              <div className="mt-0.5 text-xs text-muted-foreground truncate">{liveDetail}</div>
            )}
            {/* Inline LLM activity for scene_planning */}
            {step.active && step.id === "scene_planning" && latestLlmGen && (
              <div className="mt-1.5 flex items-center gap-2 text-xs text-muted-foreground">
                <Badge variant="secondary" className="text-[10px] font-mono py-0 px-1.5">{latestLlmGen.model}</Badge>
                <span className="text-muted-foreground/70">via {latestLlmGen.provider}</span>
                <span>{latestLlmGen.output.split(/\s+/).length} words</span>
                {latestLlmGen.fallbackUsed && <Badge variant="destructive" className="text-[10px] py-0">fallback</Badge>}
              </div>
            )}
            {/* Indeterminate shimmer for scene_planning */}
            {step.active && step.id === "scene_planning" && (
              <div className="mt-2 h-1 w-full rounded-full bg-muted/30 overflow-hidden">
                <div className="h-full w-1/3 rounded-full bg-primary/60 animate-[shimmer_1.5s_ease-in-out_infinite]" />
              </div>
            )}
            {/* Sub-progress bar for video_generation */}
            {step.active && step.id === "video_generation" && videoProgressPct > 0 && (
              <div className="mt-2 space-y-0.5">
                <div className="h-1.5 w-full rounded-full bg-muted/30 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-primary transition-all duration-300"
                    style={{ width: `${Math.min(videoProgressPct, 100)}%` }}
                  />
                </div>
                <div className="text-[10px] text-muted-foreground/70 text-right">{videoProgressPct.toFixed(0)}%</div>
              </div>
            )}
          </div>
          {showExpander && (
            <span className="shrink-0 text-muted-foreground">
              {expanded ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
            </span>
          )}
        </div>

        {/* Expanded details */}
        {expanded && shouldShowDetails && (
          <div className="border-t border-border/30 px-4 pb-4 pt-3 space-y-4">

            {/* scene_planning: plan summary + render spec */}
            {step.id === "scene_planning" && planSummary && (
              <div className="rounded-lg bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
                {planSummary}
              </div>
            )}

            {/* still_generation input prompts (one per clip) */}
            {step.id === "still_generation" && allImagePrompts.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Image prompt{allImagePrompts.length > 1 ? "s" : ""} (Animagine tags)
                </div>
                {allImagePrompts.map((p, i) => (
                  <div key={i} className="rounded-md bg-muted/30 px-3 py-2 text-xs text-muted-foreground font-mono whitespace-pre-wrap break-words max-h-28 overflow-y-auto">
                    {allImagePrompts.length > 1 && <span className="text-muted-foreground/50 mr-2">[Clip {i + 1}]</span>}
                    {p}
                  </div>
                ))}
              </div>
            )}

            {/* video_generation input prompts */}
            {step.id === "video_generation" && allVideoPrompts.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Video prompt{allVideoPrompts.length > 1 ? "s" : ""} (LTX-2.3)
                </div>
                {allVideoPrompts.map((p, i) => (
                  <div key={i} className="rounded-md bg-muted/30 px-3 py-2 text-xs text-muted-foreground font-mono whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
                    {allVideoPrompts.length > 1 && <span className="text-muted-foreground/50 mr-2">[Clip {i + 1}]</span>}
                    {p}
                  </div>
                ))}
              </div>
            )}

            {/* Output anchor stills */}
            {outputImages.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Anchor still{outputImages.length > 1 ? "s" : ""} ({outputImages.length})
                </div>
                <ImageGallery images={outputImages} />
              </div>
            )}

            {/* Output video clips */}
            {outputVideos.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Generated clip{outputVideos.length > 1 ? "s" : ""} ({outputVideos.length})
                </div>
                <div className={cn("grid gap-3", outputVideos.length > 1 ? "sm:grid-cols-2" : "")}>
                  {outputVideos.map((clip) => (
                    <div key={clip.src} className="space-y-1">
                      <VideoPreview src={clip.src} />
                      <div className="text-xs text-muted-foreground font-mono">{clip.caption}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Muxing: final assembled video */}
            {step.id === "muxing" && finalOutput && (
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Final assembled video
                </div>
                <VideoPreview src={finalOutput} />
              </div>
            )}

            {/* Error */}
            {stageError && (
              <div className="flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-xs text-red-200">
                <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                <span className="break-words">{stageError}</span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ─── component ────────────────────────────────────────────────────────────────

export default function CreateScenePage() {
  const searchParams = useSearchParams();
  const [concept, setConcept] = useState("");
  const [directorNotes, setDirectorNotes] = useState("");
  const [roughDialogue, setRoughDialogue] = useState("");
  const [resolution, setResolution] = useState("720p");
  const [aspectRatio, setAspectRatio] = useState("16:9");
  const [videoLength, setVideoLength] = useState("20_sec");
  const [style, setStyle] = useState<"realistic" | "animation">("realistic");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [running, setRunning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [currentStage, setCurrentStage] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [stages, setStages] = useState<JobStageResult[]>([]);
  const [finalOutput, setFinalOutput] = useState<string | null>(null);
  const [outputInfo, setOutputInfo] = useState<PipelineOutputInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sceneStatus, setSceneStatus] = useState<SceneStatus | null>(null);
  const [mentions, setMentions] = useState<CharacterMention[]>([]);
  const [liveDetail, setLiveDetail] = useState<string | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [liveArtifacts, setLiveArtifacts] = useState<Array<{ type: string; path: string; name: string; role: string }>>([]);
  const [liveGenerations, setLiveGenerations] = useState<LlmGeneration[]>([]);
  const [expandedGenId, setExpandedGenId] = useState<string | null>(null);
  const [llmLogOpen, setLlmLogOpen] = useState(false);
  const [liveLog, setLiveLog] = useState<LogEntry[]>([]);
  const [videoProgressPct, setVideoProgressPct] = useState(0);
  const [activityLogOpen, setActivityLogOpen] = useState(true);
  const [hwStats, setHwStats] = useState<{
    cpu_pct: number; ram_used_gb: number; ram_total_gb: number;
    gpu_util: number; vram_used_gb: number; vram_total_gb: number; gpu_temp: number;
  } | null>(null);
  const [tokenPreview, setTokenPreview] = useState<TokenResolveResult | null>(null);
  const [tokenPreviewLoading, setTokenPreviewLoading] = useState(false);
  const [trendConceptLoading, setTrendConceptLoading] = useState(false);
  const [trendConceptPhase, setTrendConceptPhase] = useState<"scanning" | "crafting">("scanning");
  const [trendInspiredBy, setTrendInspiredBy] = useState<string[]>([]);
  const [trendSources, setTrendSources] = useState<string[]>([]);
  const [trendConceptError, setTrendConceptError] = useState<string>("");
  const [lastTrendConcept, setLastTrendConcept] = useState<StoryConceptResponse | null>(null);
  const [mentionPopup, setMentionPopup] = useState<{ query: string; tokenStart: number } | null>(null);
  const [mentionFilter, setMentionFilter] = useState<CharacterMention[]>([]);

  const conceptRef = useRef<HTMLTextAreaElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const logEndRef = useRef<HTMLDivElement>(null);
  const tokenDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const urlJobIdRef = useRef(searchParams.get("job_id"));

  // ── initial load ──
  useEffect(() => {
    let ignore = false;
    const load = async () => {
      const urlJobId = urlJobIdRef.current;
      const draft = readWorkspace();
      if (draft && !ignore) {
        setConcept(String(draft.concept ?? ""));
        setDirectorNotes(String(draft.directorNotes ?? ""));
        setRoughDialogue(String(draft.roughDialogue ?? ""));
        setResolution(String(draft.resolution ?? draft.quality ?? "720p"));
        setAspectRatio(String(draft.aspectRatio ?? "16:9"));
        setVideoLength(String(draft.videoLength ?? draft.durationProfile ?? "20_sec"));
        if (draft.style === "realistic" || draft.style === "animation") setStyle(draft.style);
        if (!urlJobId) {
          setJobId(draft.jobId ? String(draft.jobId) : null);
          setJobStatus(draft.status ? String(draft.status) : null);
          setCurrentStage(draft.currentStage ? String(draft.currentStage) : null);
          setProgress(Number(draft.progress ?? 0));
          setStages(Array.isArray(draft.stages) ? draft.stages as JobStageResult[] : []);
          setFinalOutput(draft.finalOutput ? String(draft.finalOutput) : null);
        }
      }
      const [status, foundMentions, sourcesResult] = await Promise.all([
        api.setup.sceneEngineStatus().catch(() => null),
        api.assets.characters.mentions("", 25).catch(() => ({ items: [] })),
        api.trends.sources().catch(() => ({ sources: [] })),
      ]);
      if (!ignore) {
        setSceneStatus(status as SceneStatus | null);
        const chars = Array.isArray(foundMentions.items) ? foundMentions.items as CharacterMention[] : [];
        setMentions(chars);
        setMentionFilter(chars);
        setTrendSources(sourcesResult.sources);
        setLoading(false);
        if (urlJobId && !ignore) {
          setJobId(urlJobId);
          try {
            const job = await api.pipeline.status(urlJobId) as JobDetail | null;
            if (!job || ignore) return;
            setJobStatus(job.status);
            setCurrentStage(job.current_stage);
            setProgress(job.progress ?? 0);
            setStages(job.stages ?? []);
            setError(job.error ?? null);
            const ACTIVE_STATUSES = new Set(["queued", "running", "pending"]);
            const isActive = ACTIVE_STATUSES.has(job.status);
            setRunning(isActive);
            if (!isActive && (job.status === "completed" || job.status === "partially_completed")) {
              const info = await api.pipeline.outputInfo(urlJobId);
              if (ignore) return;
              setOutputInfo(info);
              if (info?.has_final_video) {
                setFinalOutput(`/api/pipeline/output/${encodeURIComponent(urlJobId)}`);
              }
            }
          } catch {
            // Job may not exist yet; polling will catch up.
          }
        }
      }
    };
    void load();
    return () => { ignore = true; };
  }, []);

  // ── persist draft ──
  useEffect(() => {
    if (loading) return;
    window.localStorage.setItem(SAVE_KEY, JSON.stringify({
      concept, directorNotes, roughDialogue, resolution, aspectRatio, videoLength, style,
      running: false, jobId, status: jobStatus, currentStage, progress, stages, finalOutput, error,
      savedAt: new Date().toISOString(),
    }));
  }, [aspectRatio, concept, currentStage, directorNotes, error, finalOutput, jobId, jobStatus, loading, progress, resolution, roughDialogue, stages, style, videoLength]);

  // ── token preview debounce ──
  useEffect(() => {
    if (tokenDebounceRef.current) clearTimeout(tokenDebounceRef.current);
    const hasTokens = /@[a-z]+\(/.test(concept);
    if (!hasTokens) { setTokenPreview(null); return; }
    tokenDebounceRef.current = setTimeout(async () => {
      setTokenPreviewLoading(true);
      try {
        const result = await api.assets.registry.resolve(concept) as TokenResolveResult;
        setTokenPreview(result);
      } catch {
        setTokenPreview(null);
      } finally {
        setTokenPreviewLoading(false);
      }
    }, 600);
    return () => { if (tokenDebounceRef.current) clearTimeout(tokenDebounceRef.current); };
  }, [concept]);

  // ── refresh job status ──
  const refresh = useCallback(async (targetJobId?: string) => {
    const id = targetJobId ?? jobId;
    if (!id) return;
    let job: JobDetail | null = null;
    try {
      job = await api.pipeline.status(id) as JobDetail | null;
    } catch (err) {
      if (err instanceof Error && err.message.includes("404")) {
        setJobId(null);
        setJobStatus(null);
        setRunning(false);
      }
      return;
    }
    if (!job) return;
    setJobStatus(job.status);
    setCurrentStage(job.current_stage);
    setProgress(job.progress ?? 0);
    setStages(job.stages ?? []);
    setError(job.error ?? null);
    if (job.status === "completed" || job.status === "partially_completed") {
      const info = await api.pipeline.outputInfo(id);
      setOutputInfo(info);
      if (info?.has_final_video) {
        setFinalOutput(`/api/pipeline/output/${encodeURIComponent(id)}`);
      } else {
        setFinalOutput(null);
      }
      setRunning(false);
    } else {
      setOutputInfo(null);
      if (!ACTIVE.has(job.status)) setRunning(false);
    }
  }, [jobId]);

  // ── auto-refresh after completion ──
  useEffect(() => {
    if (loading || !jobId) return;
    if (jobStatus !== "completed" && jobStatus !== "partially_completed") return;
    void refresh(jobId);
  }, [loading, jobId, jobStatus, refresh]);

  // ── cancel running job ──
  const cancelJob = useCallback(async () => {
    if (!jobId) return;
    try {
      await api.pipeline.cancel(jobId);
      toast.success("Job cancelled");
      setRunning(false);
      setJobStatus("cancelled");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not cancel job");
    }
  }, [jobId]);

  // ── folder / copy helpers ──
  const openOutputFolder = useCallback(async () => {
    if (!jobId) return;
    try {
      await api.pipeline.revealOutput(jobId);
      toast.success("Opened in file explorer");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not open folder");
    }
  }, [jobId]);

  const copyText = useCallback(async (text: string, msg = "Copied") => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(msg);
    } catch {
      toast.error("Could not copy");
    }
  }, []);

  // ── trending concept generator ──
  const generateTrendingConcept = useCallback(async () => {
    setTrendConceptLoading(true);
    setTrendConceptError("");
    setTrendInspiredBy([]);
    setTrendConceptPhase("scanning");
    const phaseTimer = setTimeout(() => setTrendConceptPhase("crafting"), 6000);
    try {
      const result = await api.trends.storyConcept({ max_trends: 30, regions: ["global"] });
      clearTimeout(phaseTimer);
      if (result.error && !result.concept) {
        setTrendConceptError(result.error);
        toast.error("Could not generate concept from trends");
        return;
      }
      setLastTrendConcept(result);
      setTrendInspiredBy(result.inspired_by ?? []);
      if (result.concept) setConcept(result.concept);
      if (result.director_notes) { setDirectorNotes(result.director_notes); setAdvancedOpen(true); }
      toast.success("Trending story concept generated!");
    } catch (e) {
      clearTimeout(phaseTimer);
      const msg = e instanceof Error ? e.message : "Failed to generate trending concept";
      setTrendConceptError(msg);
      toast.error(msg);
    } finally {
      setTrendConceptLoading(false);
      setTrendConceptPhase("scanning");
    }
  }, []);

  // ── WS event handler ──
  const pushLog = useCallback((type: string, stage: string, detail: string) => {
    setLiveLog((prev) => {
      const next = [...prev, { ts: Date.now(), type, stage, detail }];
      return next.length > 500 ? next.slice(-500) : next;
    });
  }, []);

  const handleWsEvent = useCallback((event: WsEvent) => {
    if (!event.type || event.type === "ping") return;
    const data = event.data ?? {};
    const stageStr = String(data.stage ?? "");

    switch (event.type) {
      case "stage_started":
        setCurrentStage(stageStr);
        setLiveDetail(`Starting ${label(stageStr)}`);
        setVideoProgressPct(0);
        pushLog("stage_started", stageStr, `Stage started: ${label(stageStr)}`);
        break;
      case "stage_completed":
        setLiveDetail(null);
        pushLog("stage_completed", stageStr, `Stage completed: ${label(stageStr)}`);
        break;
      case "stage_failed":
        setError(String(data.error ?? "Stage failed"));
        setLiveDetail(null);
        pushLog("stage_failed", stageStr, `Stage failed: ${String(data.error ?? "Unknown")}`);
        break;
      case "progress":
        if (typeof data.progress === "number") setProgress(data.progress);
        if (data.detail) setLiveDetail(String(data.detail));
        if (data.stage) setCurrentStage(String(data.stage));
        pushLog("progress", stageStr, String(data.detail ?? `Progress: ${((data.progress as number) * 100).toFixed(0)}%`));
        break;
      case "artifact_created":
        if (data.path) {
          const artifactPath = String(data.path);
          setLiveArtifacts((prev) => {
            if (prev.some((a) => a.path === artifactPath)) return prev;
            return [...prev, {
              type: String(data.artifact_type ?? ""),
              path: artifactPath,
              name: String(data.name ?? ""),
              role: String(data.role ?? ""),
            }];
          });
          pushLog("artifact", stageStr, `Artifact: ${String(data.role ?? data.name ?? artifactPath)}`);
        }
        break;
      case "clip_completed":
        setLiveDetail(`Clip ${String(data.clip_id ?? "")} completed`);
        pushLog("clip_completed", "video_generation", `Clip ${String(data.clip_id ?? "")} completed`);
        break;
      case "video_progress": {
        const pct = Number(data.percentage ?? 0);
        const clipId = String(data.clip_id ?? "");
        const step = Number(data.step ?? 0);
        const totalSteps = Number(data.total_steps ?? 0);
        const vStage = String(data.stage ?? "video_generation");
        const detail = String(data.detail ?? `${clipId}: step ${step}/${totalSteps}`);
        setLiveDetail(detail);
        setVideoProgressPct(pct);
        if (pct > 0) setProgress(pct / 100);
        if (vStage) setCurrentStage(vStage);
        if (step % 5 === 0 || step === totalSteps) {
          pushLog("video_progress", vStage, `${clipId}: step ${step}/${totalSteps} (${pct.toFixed(0)}%)`);
        }
        break;
      }
      case "text_generating":
        setLiveDetail(`Planning: ${String(data.text ?? "").slice(0, 100)}…`);
        break;
      case "llm_generation":
        setLiveGenerations((prev) => [...prev, {
          id: `gen-${Date.now()}-${prev.length}`,
          role: String(data.role ?? ""),
          model: String(data.model ?? ""),
          provider: String(data.provider ?? ""),
          systemPrompt: String(data.system_prompt ?? ""),
          inputMessages: Array.isArray(data.input_messages)
            ? (data.input_messages as Array<Record<string, string>>).map((m) => ({ role: String(m.role ?? "user"), content: String(m.content ?? "") }))
            : [],
          output: String(data.output ?? ""),
          fallbackUsed: Boolean(data.fallback_used),
          usage: typeof data.usage === "object" && data.usage !== null ? data.usage as Record<string, number> : {},
          ts: Date.now(),
        }]);
        pushLog("llm_generation", stageStr, `LLM call: ${String(data.model ?? "?")} (${String(data.role ?? "?")})`);
        break;
      case "hardware_stats":
        setHwStats({
          cpu_pct: Number(data.cpu_pct ?? 0),
          ram_used_gb: Number(data.ram_used_gb ?? 0),
          ram_total_gb: Number(data.ram_total_gb ?? 0),
          gpu_util: Number(data.gpu_util ?? 0),
          vram_used_gb: Number(data.vram_used_gb ?? 0),
          vram_total_gb: Number(data.vram_total_gb ?? 0),
          gpu_temp: Number(data.gpu_temp ?? 0),
        });
        break;
      case "job_completed":
        pushLog("job_completed", "", "Pipeline complete");
        void refresh((String(data.job_id ?? "") || jobId) ?? "");
        break;
      default:
        break;
    }
  }, [jobId, refresh, pushLog]);

  // ── WS lifecycle ──
  useEffect(() => {
    if (!jobId || !running) return;
    const url = `${wsBaseUrl()}/api/pipeline/ws/${jobId}`;
    let ws: WebSocket | null = null;
    let reconnectTimeout: ReturnType<typeof setTimeout>;
    let mounted = true;
    const connect = () => {
      if (!mounted) return;
      try {
        ws = new WebSocket(url);
        wsRef.current = ws;
        ws.onopen = () => { if (mounted) setWsConnected(true); };
        ws.onclose = () => {
          if (mounted) { setWsConnected(false); reconnectTimeout = setTimeout(connect, 3000); }
        };
        ws.onerror = () => { if (mounted) setWsConnected(false); };
        ws.onmessage = (msg) => {
          try { handleWsEvent(JSON.parse(msg.data) as WsEvent); } catch {}
        };
      } catch {
        if (mounted) setWsConnected(false);
      }
    };
    connect();
    return () => {
      mounted = false;
      clearTimeout(reconnectTimeout);
      if (ws) ws.close();
      wsRef.current = null;
      setWsConnected(false);
    };
  }, [jobId, running, handleWsEvent]);

  // ── polling ──
  useEffect(() => {
    if (!running || !jobId) return;
    const pollId = window.setInterval(() => void refresh(jobId), wsConnected ? 8000 : 4000);
    return () => window.clearInterval(pollId);
  }, [jobId, running, wsConnected, refresh]);

  // ── mention helpers ──
  const getActiveMentionQuery = (text: string, cursorPos: number) => {
    const before = text.slice(0, cursorPos);
    const match = before.match(/@char\(([^)]*)$/);
    if (!match) return null;
    return { query: match[1], tokenStart: before.length - match[0].length };
  };

  const handleConceptChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const val = e.target.value;
    setConcept(val);
    const cursor = e.target.selectionStart ?? val.length;
    const active = getActiveMentionQuery(val, cursor);
    if (active) {
      const q = active.query.toLowerCase();
      const filtered = mentions.filter(
        (m) => m.name.toLowerCase().includes(q) || m.mention_handle.toLowerCase().includes(q)
      );
      setMentionPopup(active);
      setMentionFilter(filtered.length ? filtered : mentions);
    } else {
      setMentionPopup(null);
    }
  };

  const insertMentionToken = (char: CharacterMention) => {
    const textarea = conceptRef.current;
    if (!textarea || !mentionPopup) return;
    const cursor = textarea.selectionStart ?? concept.length;
    const before = concept.slice(0, mentionPopup.tokenStart);
    const after = concept.slice(cursor);
    const token = `@char(${char.mention_handle})`;
    const next = `${before}${token}${after.startsWith(")") ? after.slice(1) : after}`;
    setConcept(next);
    setMentionPopup(null);
    setTimeout(() => {
      const pos = before.length + token.length;
      textarea.setSelectionRange(pos, pos);
      textarea.focus();
    }, 0);
  };

  const insertCharacterToken = (char: CharacterMention) => {
    const token = `@char(${char.mention_handle})`;
    setConcept((prev) => {
      const trimmed = prev.trimEnd();
      return trimmed ? `${trimmed} ${token}` : token;
    });
  };

  const extractCharacterMentions = (text: string): string[] => {
    const handles = new Set<string>();
    for (const m of text.matchAll(/@char\(([^)]+)\)/g)) handles.add(m[1].trim());
    for (const m of mentions) { if (text.includes(m.mention_token)) handles.add(m.mention_handle); }
    return [...handles];
  };

  // ── start / retry ──
  const startGeneration = async (opts?: { isRetry?: boolean }) => {
    if (!concept.trim()) return toast.error("Describe the scene you want first.");
    if (blocker) return toast.error(blocker);
    setSubmitting(true);
    setFinalOutput(null);
    setOutputInfo(null);
    setError(null);
    setLiveDetail(null);
    setLiveArtifacts([]);
    setLiveGenerations([]);
    setLiveLog([]);
    setVideoProgressPct(0);
    setExpandedGenId(null);
    setHwStats(null);
    setMentionPopup(null);
    if (opts?.isRetry) {
      setStages([]);
      setProgress(0);
      setJobId(null);
      setJobStatus(null);
      setCurrentStage(null);
    }
    try {
      const character_mentions = extractCharacterMentions(concept);
      const res = await api.pipeline.scene({
        concept, director_notes: directorNotes, rough_dialogue: roughDialogue,
        resolution, aspect_ratio: aspectRatio, video_length: videoLength, style, character_mentions,
      }) as { job_id: string; message?: string };
      setJobId(res.job_id);
      setJobStatus("running");
      setCurrentStage("scene_planning");
      setProgress(0);
      if (!opts?.isRetry) setStages([]);
      setRunning(true);
      toast.success(opts?.isRetry ? "Retrying scene generation…" : (res.message ?? "Scene generation started"));
    } catch (e) {
      const message = e instanceof Error ? e.message : "Failed to start scene generation";
      setError(message);
      toast.error(message);
    } finally {
      setSubmitting(false);
    }
  };

  // ── derived values ──
  const imageModel = String(((sceneStatus?.image_model as Record<string, unknown> | undefined)?.configured) ?? "z_image_control2_1");
  const videoModel = String(((sceneStatus?.video_model as Record<string, unknown> | undefined)?.configured) ?? "ltx2_22B_distilled_gguf_q8_0");
  const imageInstalled = (((sceneStatus?.wangp_models as Record<string, unknown> | undefined)?.image_models) as Array<Record<string, unknown>> | undefined)?.some((m) => m.model_type === imageModel && m.installed === true) ?? false;
  const videoInstalled = (((sceneStatus?.wangp_models as Record<string, unknown> | undefined)?.video_models) as Array<Record<string, unknown>> | undefined)?.some((m) => m.model_type === videoModel && m.installed === true) ?? false;
  const blocker = !sceneStatus ? null
    : !imageInstalled ? `Still model (${imageModel}) is not downloaded. Get it from Wan2GP.`
    : !videoInstalled ? `Video model (${videoModel}) is not downloaded. Get it from Wan2GP.`
    : null;

  const specs = latest<Record<string, unknown>>(stages, "render_specs");
  const clipPlan = latest<Array<Record<string, unknown>>>(stages, "clip_plan") ?? [];
  const multiClip = Boolean(latest<boolean>(stages, "story_driven_multi_clip") ?? (videoLength !== "20_sec"));
  const artifacts = useMemo(
    () => (jobId ? collectArtifacts(jobId, stages) : { refs: [], locs: [], anchors: [], frames: [], clips: [], finals: [] }),
    [jobId, stages],
  );

  const pipelineSteps = useMemo(() => pipelineStepPlan(videoLength), [videoLength]);
  const stepStates = useMemo<StepState[]>(() => {
    const byStage = new Map(stages.map((s) => [s.stage, s.status]));
    const current = currentStage ?? "";
    return pipelineSteps.map((step) => {
      const st = byStage.get(step.id);
      const done = st === "completed" || st === "skipped";
      const failed = st === "failed";
      const active = step.id === current && !done && !failed;
      return { ...step, status: st ?? "pending", done, failed, active };
    });
  }, [pipelineSteps, stages, currentStage]);

  const latestLlmGen = liveGenerations.length > 0 ? liveGenerations[liveGenerations.length - 1] : null;

  const liveImages = useMemo(() => {
    if (!jobId) return [];
    return liveArtifacts
      .filter((a) => a.type === "scene_keyframe" || a.type === "continuation_frame" || a.type === "character_still")
      .map((a) => ({ src: artifactUrl(jobId, a.path), alt: a.role, caption: a.role }));
  }, [jobId, liveArtifacts]);

  const jobDone = jobStatus === "completed" || jobStatus === "partially_completed" || jobStatus === "failed";

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [liveLog.length]);

  // ── render ────────────────────────────────────────────────────────────────

  return (
    <div className="space-y-6">
      {/* ── Page header ───────────────────────────────────────────────────── */}
      <PageHeader
        title="Create Scene"
        description="Concept → Animagine still → LTX-2.3 clip → muxed output"
      >
        <div className="flex flex-wrap items-center gap-2">
          {running && (
            wsConnected
              ? <Badge variant="secondary" className="gap-1.5 text-xs"><Wifi className="size-3" />Live</Badge>
              : <Badge variant="outline" className="gap-1.5 text-xs"><WifiOff className="size-3" />Polling</Badge>
          )}
          {running && jobId && (
            <Button size="sm" variant="destructive" onClick={() => void cancelJob()}>
              <Square className="mr-2 size-3.5" />Stop Generation
            </Button>
          )}
          {jobId && (
            <Button size="sm" variant="outline" onClick={() => void refresh()}>
              <RefreshCw className="mr-2 size-4" />Refresh
            </Button>
          )}
        </div>
      </PageHeader>

      {/* ── Main grid: Concept input + Status sidebar ─────────────────────── */}
      <div className="grid gap-6 xl:grid-cols-[1fr_300px]">

        {/* ── Left: Concept input ─────────────────────────────────────────── */}
        <Card>
          <CardHeader>
            <CardTitle>Scene concept</CardTitle>
            <CardDescription>Generate from today&apos;s trends or write your own.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">

            {/* Trending concept generator */}
            <div
              data-testid="trending-concept-card"
              className="rounded-xl border border-primary/30 bg-gradient-to-br from-primary/5 to-primary/10 p-4 space-y-3"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <div className="flex size-8 items-center justify-center rounded-lg bg-primary/20">
                    <TrendingUp className="size-4 text-primary" />
                  </div>
                  <div>
                    <div className="text-sm font-semibold">Generate from Today&apos;s Trends</div>
                    <div className="text-xs text-muted-foreground">
                      Scans the internet and crafts a video story from what&apos;s trending now
                    </div>
                  </div>
                </div>
                {lastTrendConcept && !trendConceptLoading ? (
                  <Button size="sm" variant="ghost" className="gap-1.5 text-xs" onClick={() => void generateTrendingConcept()}>
                    <RefreshCw className="size-3.5" />Regenerate
                  </Button>
                ) : null}
              </div>
              {trendSources.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <Globe className="size-3 text-muted-foreground" />
                  {trendSources.map((src) => (
                    <Badge key={src} variant="outline" className="text-xs capitalize py-0 border-primary/20">
                      {src.replace(/_/g, " ")}
                    </Badge>
                  ))}
                </div>
              ) : null}
              {trendInspiredBy.length > 0 && !trendConceptLoading ? (
                <div className="space-y-1">
                  <div className="text-xs text-muted-foreground font-medium">Inspired by:</div>
                  <div className="flex flex-wrap gap-1.5" data-testid="inspired-by-chips">
                    {trendInspiredBy.map((topic) => (
                      <Badge key={topic} variant="secondary" className="text-xs gap-1">
                        <Sparkles className="size-2.5 text-primary" />
                        {topic}
                      </Badge>
                    ))}
                  </div>
                </div>
              ) : null}
              {trendConceptError ? (
                <div className="flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-200">
                  <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                  {trendConceptError}
                </div>
              ) : null}
              {!lastTrendConcept || trendConceptLoading ? (
                <Button data-testid="generate-trending-btn" className="w-full gap-2"
                  onClick={() => void generateTrendingConcept()} disabled={trendConceptLoading}>
                  {trendConceptLoading ? (
                    <><Loader2 className="size-4 animate-spin" />
                      {trendConceptPhase === "scanning" ? "Scanning trending topics…" : "Crafting story concept…"}
                    </>
                  ) : (
                    <><TrendingUp className="size-4" />Generate Story Idea from Trends</>
                  )}
                </Button>
              ) : (
                <div className="flex items-center gap-2 text-xs text-emerald-400">
                  <Check className="size-3.5" />Concept generated — edit below or regenerate
                </div>
              )}
            </div>

            <Separator className="my-1" />
            <div className="text-xs text-muted-foreground text-center -mt-1">or write your own concept</div>

            {/* Concept textarea */}
            <div className="relative">
              <Textarea
                ref={conceptRef}
                placeholder={`Describe the scene. Example:\n@char(sakura) A quiet reunion at a late-night ramen counter.`}
                className="min-h-32 font-mono text-sm"
                value={concept}
                onChange={handleConceptChange}
                onKeyDown={(e) => {
                  if (!mentionPopup) return;
                  if (e.key === "Escape") { e.preventDefault(); setMentionPopup(null); }
                  if (e.key === "Enter" && mentionFilter.length === 1) { e.preventDefault(); insertMentionToken(mentionFilter[0]); }
                }}
                onBlur={() => setTimeout(() => setMentionPopup(null), 150)}
              />
              {mentionPopup && mentionFilter.length > 0 && (
                <div className="absolute left-0 top-full z-50 mt-1 w-72 rounded-lg border border-border bg-popover shadow-lg">
                  <div className="px-3 py-1.5 text-xs text-muted-foreground border-b border-border">
                    Click to insert <kbd className="rounded bg-muted px-1 py-0.5 text-xs">@char(handle)</kbd>
                  </div>
                  <ul className="max-h-48 overflow-y-auto py-1">
                    {mentionFilter.slice(0, 8).map((char) => (
                      <li key={char.character_id}>
                        <button type="button"
                          className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted/60 transition-colors"
                          onMouseDown={(e) => { e.preventDefault(); insertMentionToken(char); }}>
                          <UserRound className="size-3.5 shrink-0 text-muted-foreground" />
                          <span className="font-medium">{char.name}</span>
                          <span className="ml-auto font-mono text-xs text-muted-foreground">@char({char.mention_handle})</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            {/* Token preview */}
            {(tokenPreviewLoading || tokenPreview) ? (
              <div className="rounded-lg border border-border/50 bg-muted/30 p-3 text-xs space-y-2">
                <div className="flex items-center gap-2 font-medium text-muted-foreground">
                  <Layers className="size-3" />
                  {tokenPreviewLoading ? "Resolving assets…" : "Resolved assets"}
                  {tokenPreview && !tokenPreviewLoading ? (
                    <Badge variant="outline" className="ml-auto text-xs">{tokenPreview.suggested_model_route.replace(/_/g, " ")}</Badge>
                  ) : null}
                </div>
                {tokenPreview && !tokenPreviewLoading ? (
                  <>
                    {tokenPreview.characters.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {tokenPreview.characters.map((c) => (
                          <Badge key={c.character_id} variant="secondary" className="gap-1">
                            {c.name}{c.has_lora ? <span className="text-green-400">●</span> : null}
                          </Badge>
                        ))}
                      </div>
                    ) : null}
                    {tokenPreview.warnings.length > 0 ? (
                      <ul className="space-y-0.5 text-amber-400">
                        {tokenPreview.warnings.map((w, i) => <li key={i}>⚠ {w}</li>)}
                      </ul>
                    ) : null}
                  </>
                ) : null}
              </div>
            ) : null}

            {/* Style selector */}
            <div className="space-y-1.5">
              <label className="text-sm font-medium">Visual Style</label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setStyle("realistic")}
                  className={`rounded-lg border px-4 py-2.5 text-sm font-medium transition-colors ${
                    style === "realistic"
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-background text-muted-foreground hover:bg-accent"
                  }`}
                >
                  Realistic
                </button>
                <button
                  type="button"
                  onClick={() => setStyle("animation")}
                  className={`rounded-lg border px-4 py-2.5 text-sm font-medium transition-colors ${
                    style === "animation"
                      ? "border-primary bg-primary/10 text-primary"
                      : "border-border bg-background text-muted-foreground hover:bg-accent"
                  }`}
                >
                  Animation
                </button>
              </div>
            </div>

            {/* Render controls */}
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1.5">
                <label className="text-sm font-medium">Resolution</label>
                <Select value={resolution} onValueChange={(v) => v && setResolution(v)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="360p">360p</SelectItem>
                    <SelectItem value="480p">480p</SelectItem>
                    <SelectItem value="720p">720p</SelectItem>
                    <SelectItem value="1080p">1080p</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <label className="text-sm font-medium">Aspect ratio</label>
                <Select value={aspectRatio} onValueChange={(v) => v && setAspectRatio(v)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="16:9">16:9</SelectItem>
                    <SelectItem value="4:3">4:3</SelectItem>
                    <SelectItem value="1:1">1:1</SelectItem>
                    <SelectItem value="9:16">9:16</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <label className="text-sm font-medium">Duration</label>
                <Select value={videoLength} onValueChange={(v) => v && setVideoLength(v)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="20_sec">20 seconds</SelectItem>
                    <SelectItem value="1_min">1 minute</SelectItem>
                    <SelectItem value="2_min">2 minutes</SelectItem>
                    <SelectItem value="3_min">3 minutes</SelectItem>
                    <SelectItem value="5_min">5 minutes</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            {videoLength !== "20_sec" ? (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">
                <span className="font-medium">Multi-clip mode:</span> Longer runs generate multiple story-driven clips stitched together.
                {videoLength === "5_min" && " 5-minute videos use ~15 clips — expect significant generation time."}
              </div>
            ) : null}

            {blocker ? (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-100">
                {blocker} <Link href="/settings" className="underline">Open Settings</Link>
              </div>
            ) : null}

            {/* Advanced toggle */}
            <div>
              <button
                type="button"
                onClick={() => setAdvancedOpen((p) => !p)}
                className="flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
              >
                {advancedOpen ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                Advanced options
              </button>
              {advancedOpen ? (
                <div className="mt-3 grid gap-4 lg:grid-cols-2">
                  <div className="space-y-1.5">
                    <label className="text-sm font-medium">Director notes</label>
                    <Textarea className="min-h-24" placeholder="Camera language, mood, continuity rules, style notes." value={directorNotes} onChange={(e) => setDirectorNotes(e.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-sm font-medium">Rough dialogue / audio direction</label>
                    <Textarea className="min-h-24" placeholder='"I thought I had lost this place." Rain on metal awnings, low piano.' value={roughDialogue} onChange={(e) => setRoughDialogue(e.target.value)} />
                  </div>
                </div>
              ) : null}
            </div>

            {/* Character chips */}
            {mentions.length > 0 ? (
              <div className="space-y-1.5">
                <p className="text-xs text-muted-foreground">Click a character to add them:</p>
                <div className="flex flex-wrap gap-1.5">
                  {mentions.map((m) => (
                    <button key={m.character_id} type="button" onClick={() => insertCharacterToken(m)}
                      title={`Insert @char(${m.mention_handle})`}
                      className="flex items-center gap-1.5 rounded-md border border-border/60 bg-muted/40 px-2 py-1 text-xs font-medium transition hover:border-primary/50 hover:bg-muted">
                      <UserRound className="size-3 text-muted-foreground" />
                      {m.name}
                      <span className="font-mono text-muted-foreground/70">@char({m.mention_handle})</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {/* Examples */}
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((ex) => (
                <Button key={ex} type="button" size="sm" variant="outline"
                  className="h-auto whitespace-normal text-left"
                  onClick={() => setConcept(ex)}>{ex}</Button>
              ))}
            </div>

            {/* Action buttons */}
            <div className="flex flex-wrap gap-3 pt-1">
              <Button onClick={() => void startGeneration()} disabled={submitting || !!blocker}>
                {submitting ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Play className="mr-2 size-4" />}
                Generate Scene
              </Button>
              <Button variant="outline" onClick={() => {
                setConcept(""); setDirectorNotes(""); setRoughDialogue("");
                setResolution("720p"); setAspectRatio("16:9"); setVideoLength("20_sec"); setStyle("realistic"); setError(null);
              }}>Reset Draft</Button>
              {jobId && jobDone && (
                <Button variant="destructive" size="sm" onClick={() => void startGeneration({ isRetry: true })} disabled={submitting}>
                  <RotateCcw className="mr-2 size-3.5" />Retry
                </Button>
              )}
            </div>
          </CardContent>
        </Card>

        {/* ── Right: Engine status + Job summary ──────────────────────────── */}
        <div className="space-y-4">
          {/* Engine status */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Scene Engine</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {loading ? (
                <div className="flex items-center gap-2 text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" />Loading…
                </div>
              ) : (
                <>
                  <div className="flex items-center justify-between">
                    <span>Codex</span>
                    <StatusBadge status={String(((sceneStatus?.codex as Record<string, unknown> | undefined)?.status) ?? "unknown")} />
                  </div>
                  <div className="flex items-center justify-between">
                    <span>Wan2GP</span>
                    <StatusBadge status={String((((sceneStatus?.generation_engine as Record<string, unknown> | undefined)?.status as Record<string, unknown> | undefined)?.status) ?? "unknown")} />
                  </div>
                  <Separator className="my-2" />
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>Still</span>
                    <Badge variant={imageInstalled ? "secondary" : "destructive"} className="text-xs font-mono">{imageModel.slice(-20)}</Badge>
                  </div>
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>Video</span>
                    <Badge variant={videoInstalled ? "secondary" : "destructive"} className="text-xs font-mono">{videoModel.slice(-20)}</Badge>
                  </div>
                  <Link href="/settings" className="text-xs underline text-muted-foreground">Wan2GP settings →</Link>
                </>
              )}
            </CardContent>
          </Card>

          {/* Job status card — shown when a job is active/done */}
          {jobId && (
            <Card>
              <CardHeader className="pb-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">Job Status</CardTitle>
                    <div className="mt-0.5 font-mono text-xs text-muted-foreground">{jobId.slice(0, 12)}…</div>
                  </div>
                  {jobStatus ? <StatusBadge status={jobStatus} /> : null}
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {/* Overall progress bar */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-sm">
                    <span className="font-medium truncate">{label(currentStage)}</span>
                    <span className="shrink-0 text-muted-foreground ml-2">{Math.round(progress * 100)}%</span>
                  </div>
                  <Progress value={Math.round(progress * 100)} />
                  {liveDetail ? (
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <Loader2 className="size-3 animate-spin shrink-0" />{liveDetail}
                    </div>
                  ) : null}
                </div>

                {/* Render specs summary */}
                {specs ? (
                  <div className="text-xs text-muted-foreground rounded-md bg-muted/20 px-2.5 py-1.5">
                    {String(specs.width ?? "")}×{String(specs.height ?? "")} · {String(specs.fps ?? 24)}fps
                    {multiClip ? ` · ${clipPlan.length || "?"} clips` : " · 1 clip"}
                  </div>
                ) : null}

                {/* HW stats compact */}
                {hwStats && running ? (
                  <div className="font-mono text-xs text-muted-foreground rounded-md border border-border/30 bg-muted/10 px-2.5 py-2 grid grid-cols-2 gap-x-3 gap-y-0.5">
                    <span>CPU <span className="text-foreground">{hwStats.cpu_pct.toFixed(0)}%</span></span>
                    <span>GPU <span className="text-foreground">{hwStats.gpu_util.toFixed(0)}%</span></span>
                    <span>RAM <span className="text-foreground">{hwStats.ram_used_gb.toFixed(1)}G</span></span>
                    <span>VRAM <span className={cn("text-foreground", hwStats.vram_used_gb / hwStats.vram_total_gb > 0.9 ? "text-red-400" : "")}>
                      {hwStats.vram_used_gb.toFixed(1)}/{hwStats.vram_total_gb.toFixed(1)}G
                    </span></span>
                    {hwStats.gpu_temp > 0 ? (
                      <span className={cn("col-span-2", hwStats.gpu_temp > 85 ? "text-red-400" : hwStats.gpu_temp > 75 ? "text-yellow-400" : "")}>
                        GPU {hwStats.gpu_temp.toFixed(0)}°C
                      </span>
                    ) : null}
                  </div>
                ) : null}

                {/* Output folder shortcuts */}
                {(outputInfo?.pipeline_root || jobDone) && (
                  <div className="flex flex-wrap gap-2">
                    <Button type="button" variant="outline" size="sm" onClick={() => void openOutputFolder()}>
                      <FolderOpen className="mr-1.5 size-3.5" />Open folder
                    </Button>
                    {outputInfo?.pipeline_root && (
                      <Button type="button" variant="ghost" size="sm" onClick={() => void copyText(outputInfo.pipeline_root, "Path copied")}>
                        <Copy className="mr-1.5 size-3.5" />Copy path
                      </Button>
                    )}
                  </div>
                )}

                {/* Top-level error */}
                {error ? (
                  <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-100 space-y-2">
                    <div className="flex items-start gap-2">
                      <AlertCircle className="size-4 shrink-0 mt-0.5" />
                      <span className="break-words">{error}</span>
                    </div>
                  </div>
                ) : null}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      {/* ── Pipeline Timeline (full width) ────────────────────────────────── */}
      {jobId && (
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between flex-wrap gap-2">
              <CardTitle className="flex items-center gap-2">
                <Clapperboard className="size-5" />
                Pipeline Timeline
              </CardTitle>
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                {specs && (
                  <span className="font-mono">{String(specs.width ?? "")}×{String(specs.height ?? "")} · {String(specs.fps ?? 24)}fps</span>
                )}
                {multiClip && clipPlan.length > 0 && (
                  <Badge variant="outline" className="text-xs">{clipPlan.length} clip{clipPlan.length > 1 ? "s" : ""}</Badge>
                )}
              </div>
            </div>
            <CardDescription>
              Click any stage to see the prompt used and artifact produced. Stages auto-expand when active.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="space-y-0 pl-0">
              {stepStates.map((step, idx) => (
                <StageRow
                  key={step.id}
                  step={step}
                  stages={stages}
                  jobId={jobId}
                  clipPlan={clipPlan}
                  concept={concept}
                  liveDetail={step.active ? liveDetail : null}
                  finalOutput={finalOutput}
                  isLast={idx === stepStates.length - 1}
                  latestLlmGen={step.active ? latestLlmGen : null}
                  videoProgressPct={step.active ? videoProgressPct : 0}
                />
              ))}
            </div>

            {/* Live stills during generation (before still_generation stage result is populated) */}
            {running && liveImages.length > 0 && !artifacts.anchors.length && (
              <div className="mt-4 space-y-2 border-t border-border/30 pt-4">
                <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                  <ImageIcon className="size-4" />Live stills
                </div>
                <ImageGallery images={liveImages} />
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* ── Live Activity Log ──────────────────────────────────────────────── */}
      {jobId && liveLog.length > 0 && (
        <Card>
          <CardHeader className="pb-2">
            <button
              type="button"
              onClick={() => setActivityLogOpen((p) => !p)}
              className="flex w-full items-center justify-between text-left"
            >
              <CardTitle className="flex items-center gap-2 text-base">
                <ScrollText className="size-4" />
                Live Activity Log
                <Badge variant="secondary" className="text-xs">{liveLog.length}</Badge>
              </CardTitle>
              {activityLogOpen ? <ChevronDown className="size-4 text-muted-foreground" /> : <ChevronRight className="size-4 text-muted-foreground" />}
            </button>
          </CardHeader>
          {activityLogOpen && (
            <CardContent>
              <div className="max-h-64 overflow-y-auto rounded-lg border border-border/30 bg-muted/10 font-mono text-xs">
                <table className="w-full">
                  <tbody>
                    {liveLog.map((entry, idx) => (
                      <tr key={idx} className="border-b border-border/10 last:border-0 hover:bg-muted/20">
                        <td className="whitespace-nowrap px-2.5 py-1 text-muted-foreground/60 align-top">
                          {new Date(entry.ts).toLocaleTimeString()}
                        </td>
                        <td className="whitespace-nowrap px-2 py-1 align-top">
                          <Badge
                            variant={
                              entry.type === "stage_failed" ? "destructive" :
                              entry.type === "stage_completed" || entry.type === "job_completed" ? "secondary" :
                              "outline"
                            }
                            className="text-[10px] py-0 px-1.5"
                          >
                            {entry.type.replace(/_/g, " ")}
                          </Badge>
                        </td>
                        <td className="px-2 py-1 text-foreground/80 break-words">
                          {entry.detail}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div ref={logEndRef} />
              </div>
            </CardContent>
          )}
        </Card>
      )}

      {/* ── Post-completion review shortcut ─────────────────────────────────── */}
      {jobId && jobDone && jobStatus !== "failed" && (
        <Card className="border-primary/30 bg-primary/5">
          <CardContent className="flex items-center justify-between gap-4 py-4">
            <div>
              <div className="text-sm font-semibold">Pipeline finished — review your output</div>
              <div className="text-xs text-muted-foreground">Inspect all artifacts, approve or reject stills, and re-generate stages.</div>
            </div>
            <Link href={`/projects/${jobId}`}>
              <Button variant="default" size="sm" className="gap-2 whitespace-nowrap">
                <ExternalLink className="size-3.5" />
                Review Output
              </Button>
            </Link>
          </CardContent>
        </Card>
      )}

      {/* ── Final Output Card ─────────────────────────────────────────────── */}
      {finalOutput ? (
        <Card className="border-emerald-500/30 bg-emerald-500/5">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Video className="size-5 text-emerald-400" />
              Final Video Ready
            </CardTitle>
            {outputInfo?.final_video_path ? (
              <CardDescription className="font-mono text-xs break-all">{outputInfo.final_video_path}</CardDescription>
            ) : null}
          </CardHeader>
          <CardContent className="space-y-4">
            <VideoPreview src={finalOutput} />
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" size="sm" onClick={() => void openOutputFolder()}>
                <FolderOpen className="mr-2 size-3.5" />Open output folder
              </Button>
              {outputInfo?.pipeline_root ? (
                <Button type="button" variant="secondary" size="sm" onClick={() => void copyText(outputInfo.pipeline_root, "Path copied")}>
                  <Copy className="mr-2 size-3.5" />Copy folder path
                </Button>
              ) : null}
            </div>
          </CardContent>
        </Card>
      ) : outputInfo && !outputInfo.has_final_video && jobDone ? (
        <Card className="border-amber-500/30 bg-amber-500/5">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-amber-200">
              <AlertCircle className="size-5" />No final video produced
            </CardTitle>
            <CardDescription>Video generation may have failed. Check the pipeline folder for logs and partial clips.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => void openOutputFolder()}>
              <FolderOpen className="mr-2 size-3.5" />Open pipeline folder
            </Button>
            <Button type="button" variant="default" size="sm" onClick={() => void startGeneration({ isRetry: true })} disabled={submitting}>
              <RotateCcw className="mr-2 size-3.5" />Retry
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {/* ── LLM Generations (collapsed) ───────────────────────────────────── */}
      {liveGenerations.length > 0 ? (
        <Card>
          <CardHeader>
            <button
              type="button"
              onClick={() => setLlmLogOpen((p) => !p)}
              className="flex w-full items-center justify-between text-left"
            >
              <CardTitle className="flex items-center gap-2">
                LLM Generations
                <Badge variant="secondary">{liveGenerations.length}</Badge>
              </CardTitle>
              {llmLogOpen ? <ChevronDown className="size-4 text-muted-foreground" /> : <ChevronRight className="size-4 text-muted-foreground" />}
            </button>
            {llmLogOpen ? <CardDescription>Every model call during this run.</CardDescription> : null}
          </CardHeader>
          {llmLogOpen ? (
            <CardContent className="space-y-2">
              {liveGenerations.map((gen) => {
                const isOpen = expandedGenId === gen.id;
                const inputText = gen.inputMessages.map((m) => `[${m.role}] ${m.content}`).join("\n\n");
                const totalTokens = (gen.usage.input_tokens ?? 0) + (gen.usage.output_tokens ?? 0);
                return (
                  <div key={gen.id} className="rounded-lg border border-border/60 overflow-hidden">
                    <button type="button"
                      onClick={() => setExpandedGenId(isOpen ? null : gen.id)}
                      className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/40 transition-colors">
                      <Badge variant="outline" className="shrink-0 capitalize">{gen.role.replace(/_/g, " ")}</Badge>
                      <Badge variant="secondary" className="shrink-0 font-mono text-xs">{gen.model}</Badge>
                      {gen.fallbackUsed ? <Badge variant="destructive" className="shrink-0 text-xs">fallback</Badge> : null}
                      <span className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
                        {totalTokens > 0 ? <span>{totalTokens} tok</span> : null}
                        <span className="text-muted-foreground/60">{gen.provider}</span>
                        <span>{isOpen ? "▲" : "▼"}</span>
                      </span>
                    </button>
                    {isOpen ? (
                      <div className="border-t border-border/40 divide-y divide-border/30">
                        {gen.systemPrompt ? (
                          <div className="px-4 py-3 space-y-1">
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">System Prompt</div>
                            <pre className="text-xs text-muted-foreground whitespace-pre-wrap break-words max-h-40 overflow-y-auto">{gen.systemPrompt}</pre>
                          </div>
                        ) : null}
                        {inputText ? (
                          <div className="px-4 py-3 space-y-1">
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Input</div>
                            <pre className="text-xs text-foreground/80 whitespace-pre-wrap break-words max-h-52 overflow-y-auto">{inputText}</pre>
                          </div>
                        ) : null}
                        <div className="px-4 py-3 space-y-1">
                          <div className="flex items-center justify-between">
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Output</div>
                            {gen.usage.input_tokens ? (
                              <span className="text-xs text-muted-foreground">{gen.usage.input_tokens} in · {gen.usage.output_tokens ?? 0} out</span>
                            ) : null}
                          </div>
                          <pre className="text-xs text-foreground whitespace-pre-wrap break-words max-h-64 overflow-y-auto">{gen.output}</pre>
                        </div>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </CardContent>
          ) : null}
        </Card>
      ) : null}
    </div>
  );
}
