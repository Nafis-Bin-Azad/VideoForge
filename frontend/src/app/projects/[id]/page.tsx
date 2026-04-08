"use client";

import {
  AlertCircle, BookOpen, Check, ChevronDown, ChevronRight, Circle,
  Clapperboard, Clock, Download, Film, FolderOpen, Image as ImageIcon,
  Layers, Loader2, Music, RefreshCw, RotateCcw, ScrollText, Timer,
  Video, X,
} from "lucide-react";
import Link from "next/link";
import { use, useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { PageHeader, StatusBadge, VideoPreview } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { ProjectDetail, ProjectClip, JobDetail, JobStageResult } from "@/lib/types";

// ─── types ───────────────────────────────────────────────────────────────────

type ArtifactReview = { path: string; action: "approve" | "reject" };

// ─── helpers ─────────────────────────────────────────────────────────────────

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const mins = Math.floor(seconds / 60);
  const secs = (seconds % 60).toFixed(0).padStart(2, "0");
  return `${mins}m ${secs}s`;
}

function stageLabel(stage: string): string {
  return stage.replace(/_/g, " ").replace(/\b\w/g, (m) => m.toUpperCase());
}

const STAGE_ICONS: Record<string, React.ReactNode> = {
  scene_planning: <Layers className="size-3.5" />,
  still_generation: <ImageIcon className="size-3.5" />,
  video_generation: <Film className="size-3.5" />,
  muxing: <Clapperboard className="size-3.5" />,
  finalization: <Check className="size-3.5" />,
  scene_expansion: <Layers className="size-3.5" />,
  character_generation: <Circle className="size-3.5" />,
  prompt_compilation: <Layers className="size-3.5" />,
  video_verification: <Check className="size-3.5" />,
  subtitle_generation: <Film className="size-3.5" />,
  qc: <Check className="size-3.5" />,
};

// ─── inline video player ─────────────────────────────────────────────────────

function InlineVideoPlayer({ src, title }: { src: string; title?: string }) {
  return (
    <div className="overflow-hidden rounded-lg border border-border/60 bg-black">
      {title && (
        <div className="border-b border-border/40 px-3 py-1.5 text-xs font-medium text-muted-foreground">
          {title}
        </div>
      )}
      <video key={src} controls className="w-full" style={{ maxHeight: "480px" }} preload="metadata">
        <source src={src} />
        Your browser does not support this video format.
      </video>
    </div>
  );
}

// ─── expandable JSON block ───────────────────────────────────────────────────

function JsonBlock({ label, data }: { label: string; data: unknown }) {
  const [open, setOpen] = useState(false);
  if (!data) return null;
  return (
    <div className="rounded-lg border border-border/60">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 px-4 py-3 text-left text-sm font-medium hover:bg-muted/40"
      >
        {open ? <ChevronDown className="size-4 shrink-0" /> : <ChevronRight className="size-4 shrink-0" />}
        {label}
      </button>
      {open && (
        <pre className="max-h-96 overflow-auto bg-muted/20 p-4 text-xs leading-relaxed text-foreground/80">
          {JSON.stringify(data, null, 2)}
        </pre>
      )}
    </div>
  );
}

// ─── scene bible summary ─────────────────────────────────────────────────────

function SceneBibleCard({ bible }: { bible: Record<string, unknown> }) {
  const title = String(bible.title ?? bible.scene_title ?? "Untitled");
  const premise = String(bible.premise ?? bible.logline ?? "");
  const mood = String(bible.mood ?? bible.tone ?? "");
  const location = String(bible.location ?? bible.setting ?? bible.location_hint ?? "");
  const chars = Array.isArray(bible.characters)
    ? (bible.characters as unknown[]).map((c) =>
        typeof c === "object" && c !== null ? String((c as Record<string, unknown>).name ?? c) : String(c)
      )
    : [];
  const themes = Array.isArray(bible.themes) ? (bible.themes as string[]) : [];

  return (
    <div className="space-y-3">
      <h3 className="text-lg font-semibold">{title}</h3>
      {premise && <p className="text-sm text-muted-foreground">{premise}</p>}
      <div className="flex flex-wrap gap-2">
        {mood && <Badge variant="secondary">{mood}</Badge>}
        {location && <Badge variant="outline"><span className="text-muted-foreground mr-1">📍</span>{location}</Badge>}
        {themes.map((t) => <Badge key={t} variant="outline">{t}</Badge>)}
      </div>
      {chars.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-muted-foreground uppercase tracking-wider">Characters</p>
          <div className="flex flex-wrap gap-1.5">
            {chars.map((c) => <Badge key={c} variant="secondary">{c}</Badge>)}
          </div>
        </div>
      )}
    </div>
  );
}

// ─── artifact review buttons ─────────────────────────────────────────────────

function ReviewActions({
  artifactPath,
  jobId,
  reviews,
  onReviewed,
}: {
  artifactPath: string;
  jobId: string;
  reviews: Map<string, "approve" | "reject">;
  onReviewed: (path: string, action: "approve" | "reject") => void;
}) {
  const currentAction = reviews.get(artifactPath);
  const [busy, setBusy] = useState(false);

  const doReview = async (action: "approve" | "reject") => {
    setBusy(true);
    try {
      await api.pipeline.reviewArtifact(jobId, artifactPath, action);
      onReviewed(artifactPath, action);
      toast.success(`Artifact ${action === "approve" ? "approved" : "rejected"}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Review failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex items-center gap-2">
      {currentAction && (
        <Badge variant={currentAction === "approve" ? "secondary" : "destructive"} className="text-xs capitalize">
          {currentAction === "approve" ? "Approved" : "Rejected"}
        </Badge>
      )}
      <Button
        size="sm"
        variant={currentAction === "approve" ? "default" : "outline"}
        className="h-7 gap-1 text-xs"
        disabled={busy}
        onClick={() => void doReview("approve")}
      >
        <Check className="size-3" />Approve
      </Button>
      <Button
        size="sm"
        variant={currentAction === "reject" ? "destructive" : "outline"}
        className="h-7 gap-1 text-xs"
        disabled={busy}
        onClick={() => void doReview("reject")}
      >
        <X className="size-3" />Reject
      </Button>
    </div>
  );
}

// ─── pipeline stages (read-only timeline) ────────────────────────────────────

function PipelineStageRow({ stage, isLast }: { stage: JobStageResult; isLast: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const icon = STAGE_ICONS[stage.stage] ?? <Circle className="size-3.5" />;
  const done = stage.status === "completed" || stage.status === "skipped";
  const failed = stage.status === "failed";
  const duration = stage.duration_seconds ? formatDuration(stage.duration_seconds) : null;
  const outputs = (stage.outputs ?? {}) as Record<string, unknown>;
  const summary = outputs.summary as string | undefined;
  const hasOutputs = Object.keys(outputs).length > 0;

  return (
    <div className="flex gap-3">
      <div className="flex flex-col items-center">
        <div className={cn(
          "flex size-7 shrink-0 items-center justify-center rounded-full ring-1",
          done ? "bg-emerald-500/20 ring-emerald-500/40" :
          failed ? "bg-red-500/20 ring-red-500/40" :
          "bg-muted/30 ring-border/20"
        )}>
          {done ? <Check className="size-3.5 text-emerald-400" /> :
           failed ? <AlertCircle className="size-3.5 text-red-400" /> :
           <span className={cn("shrink-0", failed ? "text-red-400" : "text-muted-foreground/30")}>{icon}</span>}
        </div>
        {!isLast && (
          <div className={cn("mt-1 w-px flex-1 min-h-4", done ? "bg-emerald-500/30" : "bg-border/30")} />
        )}
      </div>

      <div className={cn(
        "flex-1 min-w-0 rounded-xl border mb-2",
        done ? "border-border/50 bg-card" :
        failed ? "border-red-500/40 bg-red-500/5" :
        "border-border/20 bg-card/50 opacity-60"
      )}>
        <div
          className={cn("flex items-center gap-3 px-4 py-3", hasOutputs && "cursor-pointer hover:bg-muted/20 transition-colors rounded-xl")}
          onClick={() => hasOutputs && setExpanded((e) => !e)}
        >
          <span className={cn("shrink-0", done ? "text-emerald-400" : failed ? "text-red-400" : "text-muted-foreground/30")}>
            {icon}
          </span>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className={cn("text-sm font-semibold", done ? "text-foreground" : failed ? "text-red-400" : "text-muted-foreground/50")}>
                {stageLabel(stage.stage)}
              </span>
              {duration && (
                <span className="flex items-center gap-1 text-xs text-muted-foreground">
                  <Timer className="size-3" />{duration}
                </span>
              )}
              {failed && <Badge variant="destructive" className="text-xs">Failed</Badge>}
            </div>
            {summary && <div className="mt-0.5 text-xs text-muted-foreground truncate">{summary}</div>}
          </div>
          {hasOutputs && (
            <span className="shrink-0 text-muted-foreground">
              {expanded ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
            </span>
          )}
        </div>

        {expanded && hasOutputs && (
          <div className="border-t border-border/30 px-4 pb-4 pt-3 space-y-3">
            {stage.error && (
              <div className="flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-xs text-red-200">
                <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                <span className="break-words">{stage.error}</span>
              </div>
            )}
            <pre className="max-h-64 overflow-auto rounded-md bg-muted/20 p-3 text-xs text-foreground/80 whitespace-pre-wrap break-words">
              {JSON.stringify(outputs, null, 2)}
            </pre>
          </div>
        )}
      </div>
    </div>
  );
}

// ─── clip row with review ────────────────────────────────────────────────────

function ClipRow({
  clip,
  jobId,
  reviews,
  onReviewed,
}: {
  clip: ProjectClip;
  jobId: string;
  reviews: Map<string, "approve" | "reject">;
  onReviewed: (path: string, action: "approve" | "reject") => void;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="rounded-lg border border-border/60 bg-card/60">
      <button
        type="button"
        onClick={() => setExpanded((o) => !o)}
        className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/20"
      >
        {expanded ? <ChevronDown className="size-4 shrink-0" /> : <ChevronRight className="size-4 shrink-0" />}
        <Film className="size-4 shrink-0 text-muted-foreground" />
        <span className="flex-1 truncate font-mono text-xs">{clip.filename}</span>
        {reviews.get(clip.url) && (
          <Badge variant={reviews.get(clip.url) === "approve" ? "secondary" : "destructive"} className="text-[10px]">
            {reviews.get(clip.url) === "approve" ? "Approved" : "Rejected"}
          </Badge>
        )}
        {clip.duration && (
          <span className="flex items-center gap-1 text-xs text-muted-foreground">
            <Clock className="size-3" />{clip.duration}s
          </span>
        )}
      </button>
      {expanded && (
        <div className="border-t border-border/40 p-4 space-y-4">
          {clip.prompt && (
            <div>
              <p className="mb-1 text-xs font-medium text-muted-foreground uppercase tracking-wider">Prompt</p>
              <p className="text-sm leading-relaxed text-foreground/80">{clip.prompt}</p>
            </div>
          )}
          <InlineVideoPlayer src={clip.url} title={clip.filename} />
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <ReviewActions artifactPath={clip.url} jobId={jobId} reviews={reviews} onReviewed={onReviewed} />
            <a href={clip.url} download className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
              <Download className="size-3" />Download
            </a>
          </div>
        </div>
      )}
    </div>
  );
}

// ─── main page ───────────────────────────────────────────────────────────────

export default function ProjectDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [loading, setLoading] = useState(true);
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [selectedStill, setSelectedStill] = useState<string | null>(null);
  const [jobDetail, setJobDetail] = useState<JobDetail | null>(null);
  const [reviews, setReviews] = useState<Map<string, "approve" | "reject">>(new Map());
  const [regenerating, setRegenerating] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [detail, job] = await Promise.all([
        api.pipeline.projectDetail(id),
        api.pipeline.status(id).catch(() => null) as Promise<JobDetail | null>,
      ]);
      setProject(detail);
      setJobDetail(job);

      const existingReviews = new Map<string, "approve" | "reject">();
      const manifestReviews = (detail.manifest as Record<string, unknown>)?.artifact_reviews;
      if (Array.isArray(manifestReviews)) {
        for (const r of manifestReviews as ArtifactReview[]) {
          existingReviews.set(r.path, r.action);
        }
      }
      setReviews(existingReviews);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load project.");
      setProject(null);
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  const openFolder = async () => {
    if (!project?.job_id) return;
    try {
      await api.pipeline.revealOutput(project.job_id);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not open folder");
    }
  };

  const handleReviewed = useCallback((path: string, action: "approve" | "reject") => {
    setReviews((prev) => {
      const next = new Map(prev);
      next.set(path, action);
      return next;
    });
  }, []);

  const handleRegenerate = useCallback(async (stage: "still_generation" | "video_generation" | "muxing") => {
    if (!project?.job_id) return;
    setRegenerating(stage);
    try {
      const result = await api.pipeline.regenerateStage(project.job_id, stage);
      toast.success(`Re-generation started for ${stageLabel(stage)} — new job: ${result.new_job_id.slice(0, 12)}…`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Re-generation failed");
    } finally {
      setRegenerating(null);
    }
  }, [project?.job_id]);

  const pipelineStages = useMemo(() => jobDetail?.stages ?? [], [jobDetail]);

  if (loading && !project) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-80" />
        <div className="grid gap-4 md:grid-cols-3">
          <Skeleton className="h-32" /><Skeleton className="h-32" /><Skeleton className="h-32" />
        </div>
        <Skeleton className="h-48 w-full" />
      </div>
    );
  }

  if (!project) {
    return (
      <div className="space-y-4">
        <Link href="/projects">
          <Button variant="outline" size="sm">← Back to Projects</Button>
        </Link>
        <div className="flex items-center gap-2 rounded-lg border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          Project not found or output folder missing.
        </div>
      </div>
    );
  }

  const statusColor = project.manifest?.status === "completed"
    ? "text-green-600"
    : project.manifest?.status === "failed"
      ? "text-red-600"
      : "text-yellow-600";

  return (
    <div className="space-y-6">

      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href="/projects">
            <Button variant="ghost" size="sm" className="mb-2 -ml-2 text-muted-foreground">
              ← Projects
            </Button>
          </Link>
          <h1 className="text-2xl font-bold leading-tight">
            {project.scene_slug.replace(/_/g, " ")}
          </h1>
          <p className="mt-1 font-mono text-xs text-muted-foreground">{project.job_id}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => void load()}>
            <RefreshCw className="mr-2 size-3.5" />Refresh
          </Button>
          <Button size="sm" variant="outline" onClick={() => void openFolder()}>
            <FolderOpen className="mr-2 size-3.5" />Open Folder
          </Button>
          <Link href={`/create-scene?job_id=${project.job_id}`}>
            <Button size="sm" variant="outline">
              <Clapperboard className="mr-2 size-3.5" />Live View
            </Button>
          </Link>
        </div>
      </div>

      {/* Stats row */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { label: "Status", value: <span className={cn("capitalize font-medium", statusColor)}>{String(project.manifest?.status ?? "—")}</span> },
          { label: "Clips", value: project.clips.length },
          { label: "Stills", value: project.stills.length },
          { label: "Final Video", value: project.has_final_video ? "Ready" : "—" },
        ].map(({ label, value }) => (
          <Card key={label} className="border-border/60 bg-card/80">
            <CardContent className="py-3">
              <p className="text-xs text-muted-foreground">{label}</p>
              <p className="mt-1 text-base font-semibold">{value}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Final Video + Actions */}
      {project.has_final_video && project.final_video_url && (
        <Card className="border-primary/30 bg-card/90">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Video className="size-4 text-primary" />
              Final Output
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <InlineVideoPlayer src={project.final_video_url} title="final output" />
            <div className="flex flex-wrap items-center gap-2">
              <ReviewActions
                artifactPath={project.final_video_url}
                jobId={project.job_id}
                reviews={reviews}
                onReviewed={handleReviewed}
              />
              <Separator orientation="vertical" className="mx-1 h-6" />
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 text-xs"
                disabled={regenerating === "muxing"}
                onClick={() => void handleRegenerate("muxing")}
              >
                {regenerating === "muxing" ? <Loader2 className="size-3 animate-spin" /> : <RotateCcw className="size-3" />}
                Re-mux
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-7 gap-1 text-xs"
                disabled={regenerating === "video_generation"}
                onClick={() => void handleRegenerate("video_generation")}
              >
                {regenerating === "video_generation" ? <Loader2 className="size-3 animate-spin" /> : <RotateCcw className="size-3" />}
                Re-generate Video
              </Button>
              <a href={project.final_video_url} download className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground ml-auto">
                <Download className="size-3" />Download
              </a>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Tabbed detail */}
      <Tabs defaultValue="planning" className="gap-4">
        <TabsList variant="line" className="w-full flex-wrap justify-start gap-1">
          <TabsTrigger value="planning" className="gap-1.5">
            <BookOpen className="size-4" />Story &amp; Planning
          </TabsTrigger>
          <TabsTrigger value="stills" className="gap-1.5">
            <ImageIcon className="size-4" />Stills ({project.stills.length})
          </TabsTrigger>
          <TabsTrigger value="clips" className="gap-1.5">
            <Film className="size-4" />Clips ({project.clips.length})
          </TabsTrigger>
          {pipelineStages.length > 0 && (
            <TabsTrigger value="stages" className="gap-1.5">
              <Layers className="size-4" />Pipeline Stages ({pipelineStages.length})
            </TabsTrigger>
          )}
          {project.has_audio && (
            <TabsTrigger value="audio" className="gap-1.5">
              <Music className="size-4" />Audio
            </TabsTrigger>
          )}
          <TabsTrigger value="raw" className="gap-1.5">
            <ScrollText className="size-4" />Raw Data
          </TabsTrigger>
        </TabsList>

        {/* Planning tab */}
        <TabsContent value="planning" className="space-y-4">
          {project.scene_bible ? (
            <Card className="border-border/60 bg-card/80">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <BookOpen className="size-4" />Scene Bible
                </CardTitle>
              </CardHeader>
              <CardContent>
                <SceneBibleCard bible={project.scene_bible} />
              </CardContent>
            </Card>
          ) : (
            <p className="text-sm text-muted-foreground">No scene bible found.</p>
          )}

          {project.scene_input && (
            <Card className="border-border/60 bg-card/80">
              <CardHeader>
                <CardTitle className="text-base">Scene Input</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {Object.entries(project.scene_input).filter(([, v]) => v).map(([k, v]) => (
                  <div key={k} className="grid grid-cols-[160px_1fr] gap-2 text-sm">
                    <span className="font-medium capitalize text-muted-foreground">{k.replace(/_/g, " ")}</span>
                    <span className="break-words">
                      {Array.isArray(v) ? v.join(", ") : String(v)}
                    </span>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {project.clip_plan && (
            <Card className="border-border/60 bg-card/80">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Clapperboard className="size-4" />Clip Plan
                </CardTitle>
              </CardHeader>
              <CardContent>
                {Array.isArray(project.clip_plan) ? (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="border-b border-border/60 text-muted-foreground">
                          <th className="pb-2 text-left font-medium">Clip ID</th>
                          <th className="pb-2 text-left font-medium">Duration</th>
                          <th className="pb-2 text-left font-medium">Mode</th>
                          <th className="pb-2 text-left font-medium">Shot Type</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40">
                        {(project.clip_plan as Record<string, unknown>[]).map((c, i) => (
                          <tr key={i} className="text-foreground/80">
                            <td className="py-2 font-mono">{String(c.clip_id ?? i + 1)}</td>
                            <td className="py-2">{String(c.duration_seconds ?? c.duration ?? "—")}s</td>
                            <td className="py-2 capitalize">{String(c.generation_mode ?? c.mode ?? "—")}</td>
                            <td className="py-2 capitalize">{String(c.shot_type ?? "—")}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <pre className="max-h-64 overflow-auto text-xs">{JSON.stringify(project.clip_plan, null, 2)}</pre>
                )}
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* Stills tab with review */}
        <TabsContent value="stills">
          {project.stills.length === 0 ? (
            <p className="text-sm text-muted-foreground">No stills generated.</p>
          ) : (
            <>
              <div className="flex items-center justify-between mb-3">
                <div className="text-sm text-muted-foreground">
                  {project.stills.length} still{project.stills.length > 1 ? "s" : ""} generated
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  className="gap-1 text-xs"
                  disabled={regenerating === "still_generation"}
                  onClick={() => void handleRegenerate("still_generation")}
                >
                  {regenerating === "still_generation" ? <Loader2 className="size-3 animate-spin" /> : <RotateCcw className="size-3" />}
                  Re-generate Stills
                </Button>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
                {project.stills.map((url) => {
                  const reviewAction = reviews.get(url);
                  return (
                    <div key={url} className="space-y-2">
                      <button
                        type="button"
                        onClick={() => setSelectedStill(selectedStill === url ? null : url)}
                        className={cn(
                          "relative overflow-hidden rounded-lg border transition hover:border-primary/50 w-full",
                          selectedStill === url ? "border-primary ring-2 ring-primary/30" : "border-border/60"
                        )}
                      >
                        <img
                          src={url}
                          alt={url.split("/").pop() ?? "still"}
                          className="aspect-video w-full object-cover"
                        />
                        {reviewAction && (
                          <div className={cn(
                            "absolute top-1.5 right-1.5 flex size-5 items-center justify-center rounded-full",
                            reviewAction === "approve" ? "bg-emerald-500/90" : "bg-red-500/90"
                          )}>
                            {reviewAction === "approve" ? <Check className="size-3 text-white" /> : <X className="size-3 text-white" />}
                          </div>
                        )}
                      </button>
                      <ReviewActions artifactPath={url} jobId={project.job_id} reviews={reviews} onReviewed={handleReviewed} />
                    </div>
                  );
                })}
              </div>
              {selectedStill && (
                <div className="mt-4 space-y-3">
                  <img
                    src={selectedStill}
                    alt="expanded still"
                    className="mx-auto max-h-[60vh] rounded-xl border border-border/60 object-contain shadow-lg"
                  />
                  <div className="flex items-center justify-center gap-3">
                    <p className="font-mono text-xs text-muted-foreground">
                      {selectedStill.split("/").pop()}
                    </p>
                    <a href={selectedStill} download className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                      <Download className="size-3" />Download
                    </a>
                  </div>
                  <div className="flex justify-center">
                    <ReviewActions artifactPath={selectedStill} jobId={project.job_id} reviews={reviews} onReviewed={handleReviewed} />
                  </div>
                </div>
              )}
            </>
          )}
        </TabsContent>

        {/* Clips tab with review */}
        <TabsContent value="clips" className="space-y-3">
          {project.clips.length === 0 ? (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground">No clips found.</p>
              <Button
                size="sm"
                variant="outline"
                className="gap-1 text-xs"
                disabled={regenerating === "video_generation"}
                onClick={() => void handleRegenerate("video_generation")}
              >
                {regenerating === "video_generation" ? <Loader2 className="size-3 animate-spin" /> : <RotateCcw className="size-3" />}
                Re-generate Video
              </Button>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between mb-1">
                <div className="text-sm text-muted-foreground">
                  {project.clips.length} clip{project.clips.length > 1 ? "s" : ""}
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  className="gap-1 text-xs"
                  disabled={regenerating === "video_generation"}
                  onClick={() => void handleRegenerate("video_generation")}
                >
                  {regenerating === "video_generation" ? <Loader2 className="size-3 animate-spin" /> : <RotateCcw className="size-3" />}
                  Re-generate All Clips
                </Button>
              </div>
              {project.clips.map((clip) => (
                <ClipRow key={clip.url} clip={clip} jobId={project.job_id} reviews={reviews} onReviewed={handleReviewed} />
              ))}
            </>
          )}
        </TabsContent>

        {/* Pipeline Stages tab */}
        {pipelineStages.length > 0 && (
          <TabsContent value="stages" className="space-y-2">
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Clapperboard className="size-4" />Pipeline Stages
                </CardTitle>
                <CardDescription>
                  Stage-by-stage breakdown of this pipeline run. Click a stage to see its outputs.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-0 pl-0">
                  {pipelineStages.map((stage, idx) => (
                    <PipelineStageRow
                      key={`${stage.stage}-${idx}`}
                      stage={stage}
                      isLast={idx === pipelineStages.length - 1}
                    />
                  ))}
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        )}

        {/* Audio tab */}
        {project.has_audio && (
          <TabsContent value="audio" className="space-y-3">
            {project.audio_outputs.map((url) => (
              <Card key={url} className="border-border/60 bg-card/80">
                <CardContent className="pt-4 space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="font-mono text-xs text-muted-foreground">{url.split("/").pop()}</p>
                    <a href={url} download className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                      <Download className="size-3" />Download
                    </a>
                  </div>
                  <audio controls className="w-full" src={url}>
                    Your browser does not support audio playback.
                  </audio>
                </CardContent>
              </Card>
            ))}
          </TabsContent>
        )}

        {/* Raw Data tab */}
        <TabsContent value="raw" className="space-y-3">
          <JsonBlock label="Manifest" data={project.manifest} />
          <JsonBlock label="Scene Bible JSON" data={project.scene_bible} />
          <JsonBlock label="Clip Plan JSON" data={project.clip_plan} />
          <JsonBlock label="Scene Input JSON" data={project.scene_input} />
          <JsonBlock label="Shot Plans JSON" data={project.shot_plans} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
