"use client";

import {
  Activity, AlertCircle, BookOpen, Check, ChevronRight, Clapperboard,
  Clock, Film, Loader2, Play, RefreshCw, ScanSearch, Sparkles, TrendingUp, Zap,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { PageHeader, StatusBadge } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type {
  AutoModeState, GeneratedStory, TrendResearchResponse, TrendToVideoResponse,
} from "@/lib/types";
import { cn } from "@/lib/utils";

// ─── types ─────────────────────────────────────────────────────────────────────

interface TrendItem {
  id: string;
  title: string;
  source: string;
  description: string;
  url: string;
  score: number;
  tags: string[];
}

type PanelStage =
  | "idle"
  | "researching"
  | "researched"
  | "generating"
  | "story_ready"
  | "launching"
  | "launched";

// ─── helpers ──────────────────────────────────────────────────────────────────

function sourceColor(src: string) {
  const map: Record<string, string> = {
    google_trends: "bg-blue-500/20 text-blue-300 border-blue-500/30",
    reddit: "bg-orange-500/20 text-orange-300 border-orange-500/30",
    hackernews: "bg-amber-500/20 text-amber-300 border-amber-500/30",
    news_rss: "bg-emerald-500/20 text-emerald-300 border-emerald-500/30",
    github_trending: "bg-purple-500/20 text-purple-300 border-purple-500/30",
    youtube_trending: "bg-red-500/20 text-red-300 border-red-500/30",
  };
  return map[src] ?? "bg-muted/40 text-muted-foreground border-border/60";
}

function timeAgo(iso: string | null) {
  if (!iso) return null;
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.round(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.round(hrs / 24)}d ago`;
}

// ─── component ────────────────────────────────────────────────────────────────

export default function TrendsPage() {
  const [scanning, setScanning] = useState(false);
  const [trends, setTrends] = useState<TrendItem[]>([]);
  const [selected, setSelected] = useState<TrendItem | null>(null);

  // detail panel state
  const [panelStage, setPanelStage] = useState<PanelStage>("idle");
  const [research, setResearch] = useState<TrendResearchResponse | null>(null);
  const [story, setStory] = useState<GeneratedStory | null>(null);
  const [videoResult, setVideoResult] = useState<TrendToVideoResponse | null>(null);
  const [editableConcept, setEditableConcept] = useState("");
  const [conceptEdited, setConceptEdited] = useState(false);

  // auto mode
  const [autoMode, setAutoMode] = useState<AutoModeState | null>(null);
  const [autoToggling, setAutoToggling] = useState(false);
  const logsEndRef = useRef<HTMLDivElement>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // ── load sources + auto-mode state on mount ──
  useEffect(() => {
    void (async () => {
      try {
        const am = await api.trends.autoMode.get();
        setAutoMode(am);
      } catch {}
    })();
  }, []);

  // ── poll auto-mode state when enabled ──
  useEffect(() => {
    if (pollRef.current) clearInterval(pollRef.current);
    if (autoMode?.enabled || autoMode?.status !== "idle") {
      pollRef.current = setInterval(async () => {
        try {
          const am = await api.trends.autoMode.get();
          setAutoMode(am);
        } catch {}
      }, 5000);
    }
    return () => { if (pollRef.current) clearInterval(pollRef.current); };
  }, [autoMode?.enabled, autoMode?.status]);

  // ── auto-scroll logs ──
  useEffect(() => {
    logsEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [autoMode?.logs]);

  // ── scan ──
  const runScan = useCallback(async () => {
    setScanning(true);
    setTrends([]);
    setSelected(null);
    setPanelStage("idle");
    try {
      const res = await api.trends.scan() as {
        raw_trends?: Array<{
          topic: string; source: string; description: string; url: string; raw_score: number;
          metadata?: { tags?: string[] };
        }>;
        top_clusters?: Array<{ canonical_topic: string; source_coverage: string[]; composite_score: number }>;
      };
      // raw_trends gives us individual items with source labels
      const items: TrendItem[] = (res.raw_trends ?? []).map((t, i) => ({
        id: `${i}-${t.topic}`,
        title: t.topic,
        source: t.source,
        description: t.description ?? "",
        url: t.url ?? "",
        score: t.raw_score ?? 0,
        tags: t.metadata?.tags ?? [],
      }));
      // deduplicate by title
      const seen = new Set<string>();
      const deduped = items.filter((t) => {
        const k = t.title.toLowerCase().slice(0, 60);
        if (seen.has(k)) return false;
        seen.add(k);
        return true;
      });
      setTrends(deduped.slice(0, 80));
      toast.success(`Scanned ${deduped.length} trends from ${new Set(items.map(t => t.source)).size} sources`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Scan failed");
    } finally {
      setScanning(false);
    }
  }, []);

  // ── select trend → research ──
  const selectAndResearch = useCallback(async (item: TrendItem) => {
    setSelected(item);
    setResearch(null);
    setStory(null);
    setVideoResult(null);
    setEditableConcept("");
    setConceptEdited(false);
    setPanelStage("researching");
    try {
      const res = await api.trends.researchTopic(item.title, 10);
      setResearch(res);
      setPanelStage("researched");
      if (res.error && !res.context) {
        toast.warning("Limited research data available — you can still generate a story");
      }
    } catch (e) {
      setPanelStage("researched");
      toast.error("Research failed — proceeding with trend data only");
    }
  }, []);

  // ── generate story from research ──
  const generateStory = useCallback(async () => {
    if (!selected) return;
    setPanelStage("generating");
    try {
      const res = await api.trends.generateStory({
        topic: selected.title,
        context: research?.context ?? selected.description,
        summary: research?.summary ?? "",
        mood: "",
      });
      setStory(res);
      setEditableConcept(res.concept ?? "");
      setConceptEdited(false);
      setPanelStage("story_ready");
      if (res.error && !res.concept) {
        toast.error(`Story generation failed: ${res.error}`);
        setPanelStage("researched");
      } else {
        toast.success("Story generated!");
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Story generation failed");
      setPanelStage("researched");
    }
  }, [selected, research]);

  // ── launch video pipeline ──
  const launchVideo = useCallback(async () => {
    if (!selected) return;
    setPanelStage("launching");
    try {
      const res = await api.trends.trendToVideo({
        topic: selected.title,
        context: research?.context ?? "",
        concept: editableConcept || story?.concept || "",
        director_notes: story?.director_notes ?? "",
        premise: story?.premise ?? "",
        mood: story?.mood ?? "",
        location_hint: story?.location_hint ?? "",
        video_length: "20_sec",
        resolution: "720p",
        aspect_ratio: "16:9",
      });
      setVideoResult(res);
      setPanelStage("launched");
      if (res.error) {
        toast.error(res.error);
        setPanelStage("story_ready");
      } else {
        toast.success(`Pipeline started! Job ${res.job_id.slice(0, 8)}`);
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Pipeline launch failed");
      setPanelStage("story_ready");
    }
  }, [selected, research, story, editableConcept]);

  // ── auto mode toggle ──
  const toggleAutoMode = useCallback(async (enabled: boolean) => {
    setAutoToggling(true);
    try {
      const res = await api.trends.autoMode.set({
        enabled,
        interval_minutes: autoMode?.interval_minutes ?? 30,
        max_videos_per_run: autoMode?.max_videos_per_run ?? 1,
      });
      setAutoMode(res);
      toast.success(enabled ? "Auto mode enabled" : "Auto mode disabled");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to toggle auto mode");
    } finally {
      setAutoToggling(false);
    }
  }, [autoMode]);

  // ─── render ─────────────────────────────────────────────────────────────────

  return (
    <div className="flex h-full flex-col gap-6">
      <PageHeader title="Trends" description="Scan trending topics, generate video stories, and launch videos.">
        <Button onClick={() => void runScan()} disabled={scanning} className="gap-2">
          {scanning ? <Loader2 className="size-4 animate-spin" /> : <ScanSearch className="size-4" />}
          {scanning ? "Scanning…" : "Scan Trends"}
        </Button>
      </PageHeader>

      {/* Auto Mode banner */}
      <Card className={cn(
        "border transition-colors",
        autoMode?.enabled
          ? "border-primary/40 bg-primary/5"
          : "border-border/60 bg-card/50"
      )}>
        <CardContent className="flex flex-wrap items-center justify-between gap-4 py-4">
          <div className="flex items-center gap-3">
            <div className={cn(
              "flex size-9 items-center justify-center rounded-lg",
              autoMode?.enabled ? "bg-primary/20" : "bg-muted/40"
            )}>
              <Zap className={cn("size-5", autoMode?.enabled ? "text-primary" : "text-muted-foreground")} />
            </div>
            <div>
              <div className="flex items-center gap-2 font-semibold">
                Auto Mode
                {autoMode?.enabled ? (
                  <span className="flex items-center gap-1 text-xs font-normal text-emerald-400">
                    <span className="size-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    {autoMode.status === "idle" ? "Idle" :
                     autoMode.status === "scanning" ? "Scanning…" :
                     autoMode.status === "generating" ? "Generating…" :
                     "Running pipeline"}
                  </span>
                ) : null}
              </div>
              <p className="text-xs text-muted-foreground">
                {autoMode?.enabled
                  ? `Runs every ${autoMode.interval_minutes}m · ${autoMode.runs_completed} completed`
                  : "Automatically scan trends, generate stories, and create videos on a schedule"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            {autoMode?.last_run_at ? (
              <span className="text-xs text-muted-foreground">
                Last: {timeAgo(autoMode.last_run_at)}
                {autoMode.next_run_at && !autoMode.enabled === false
                  ? ` · Next: ${timeAgo(autoMode.next_run_at)}`
                  : ""}
              </span>
            ) : null}
            {autoMode?.current_job_ids.length ? (
              <Link href="/jobs">
                <Badge variant="secondary" className="gap-1 text-xs">
                  <Activity className="size-3" />
                  {autoMode.current_job_ids.length} running
                </Badge>
              </Link>
            ) : null}
            <Switch
              checked={autoMode?.enabled ?? false}
              disabled={autoToggling}
              onCheckedChange={(v) => void toggleAutoMode(v)}
            />
          </div>
        </CardContent>

        {/* Auto-mode logs */}
        {autoMode?.logs && autoMode.logs.length > 0 ? (
          <div className="border-t border-border/40 px-4 pb-3">
            <ScrollArea className="h-32 font-mono text-xs text-muted-foreground pt-2">
              {autoMode.logs.slice(-60).map((line, i) => (
                <div key={i} className="py-px">{line}</div>
              ))}
              <div ref={logsEndRef} />
            </ScrollArea>
          </div>
        ) : null}
      </Card>

      {/* Main content: trend grid + detail panel */}
      <div className="grid flex-1 gap-6 xl:grid-cols-[1fr_420px]">

        {/* Left: trend cards */}
        <div className="space-y-4">
          {scanning && trends.length === 0 ? (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 9 }).map((_, i) => (
                <div key={i} className="h-24 animate-pulse rounded-xl border border-border/40 bg-muted/20" />
              ))}
            </div>
          ) : trends.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-4 py-24 text-center">
              <TrendingUp className="size-12 text-muted-foreground/40" />
              <div>
                <p className="font-medium text-muted-foreground">No trends yet</p>
                <p className="text-sm text-muted-foreground/60">Click &quot;Scan Trends&quot; to pull live data</p>
              </div>
              <Button onClick={() => void runScan()} disabled={scanning} variant="outline" className="gap-2">
                <ScanSearch className="size-4" />Scan now
              </Button>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <span>{trends.length} trends</span>
                <span>·</span>
                <span>Click any card to research &amp; generate a story</span>
              </div>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {trends.map((item) => {
                  const isSelected = selected?.id === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => void selectAndResearch(item)}
                      className={cn(
                        "group rounded-xl border p-3 text-left transition-all",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        isSelected
                          ? "border-primary/60 bg-primary/10 shadow-md"
                          : "border-border/60 bg-card/50 hover:border-primary/30 hover:bg-card/80 hover:shadow-sm"
                      )}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className={cn(
                          "text-xs font-medium border rounded px-1.5 py-0.5 shrink-0",
                          sourceColor(item.source)
                        )}>
                          {item.source.replace(/_/g, " ")}
                        </span>
                        {isSelected ? <Check className="size-3.5 shrink-0 text-primary mt-0.5" /> : null}
                      </div>
                      <p className="mt-2 line-clamp-2 text-sm font-medium leading-tight">{item.title}</p>
                      {item.description ? (
                        <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{item.description}</p>
                      ) : null}
                      <div className="mt-2 flex items-center justify-between">
                        <span className="text-xs text-muted-foreground/60">
                          score {item.score.toFixed(0)}
                        </span>
                        <ChevronRight className="size-3.5 text-muted-foreground/40 group-hover:text-muted-foreground transition-colors" />
                      </div>
                    </button>
                  );
                })}
              </div>
            </>
          )}
        </div>

        {/* Right: detail panel */}
        <div className="space-y-4">
          {!selected ? (
            <Card className="border-border/40 bg-card/30">
              <CardContent className="flex flex-col items-center justify-center gap-3 py-16 text-center">
                <Sparkles className="size-10 text-muted-foreground/30" />
                <p className="text-sm text-muted-foreground">Select a trend to research it and generate a video story</p>
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-4">

              {/* Topic header */}
              <Card className="border-primary/20 bg-primary/5">
                <CardContent className="py-4 space-y-2">
                  <div className="flex items-center gap-2">
                    <span className={cn(
                      "text-xs font-medium border rounded px-1.5 py-0.5",
                      sourceColor(selected.source)
                    )}>
                      {selected.source.replace(/_/g, " ")}
                    </span>
                  </div>
                  <h2 className="font-semibold leading-snug">{selected.title}</h2>
                  {selected.description ? (
                    <p className="text-xs text-muted-foreground">{selected.description}</p>
                  ) : null}
                </CardContent>
              </Card>

              {/* Research section */}
              <Card className="border-border/60">
                <CardHeader className="pb-2">
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <BookOpen className="size-4" />
                    Research
                    {panelStage === "researching" ? (
                      <Loader2 className="size-3.5 animate-spin text-muted-foreground ml-auto" />
                    ) : research ? (
                      <Check className="size-3.5 text-emerald-400 ml-auto" />
                    ) : null}
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  {panelStage === "researching" ? (
                    <div className="space-y-2">
                      <Progress value={0} className="h-1 animate-pulse" />
                      <p className="text-xs text-muted-foreground">
                        Searching Wikipedia, DuckDuckGo, news sources…
                      </p>
                    </div>
                  ) : research ? (
                    <div className="space-y-2">
                      {research.summary ? (
                        <p className="text-xs leading-relaxed text-muted-foreground line-clamp-4">
                          {research.summary}
                        </p>
                      ) : null}
                      {research.sources.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {research.sources.slice(0, 3).map((s) => (
                            <a key={s} href={s} target="_blank" rel="noopener noreferrer"
                              className="text-xs text-primary/70 underline underline-offset-2 line-clamp-1 max-w-[180px]">
                              {s.replace(/^https?:\/\//, "").slice(0, 40)}
                            </a>
                          ))}
                        </div>
                      ) : null}
                      {research.error ? (
                        <p className="text-xs text-amber-400">{research.error}</p>
                      ) : null}
                    </div>
                  ) : null}

                  {/* Generate story button */}
                  {(panelStage === "researched" || panelStage === "researching") ? (
                    <Button
                      className="w-full gap-2"
                      onClick={() => void generateStory()}
                      disabled={panelStage !== "researched"}
                    >
                      {panelStage === "researched" ? (
                        <><Sparkles className="size-4" />Generate Video Story</>
                      ) : (
                        <><Loader2 className="size-4 animate-spin" />Researching…</>
                      )}
                    </Button>
                  ) : null}
                </CardContent>
              </Card>

              {/* Story section */}
              {(panelStage === "generating" || panelStage === "story_ready" || panelStage === "launching" || panelStage === "launched") ? (
                <Card className="border-border/60">
                  <CardHeader className="pb-2">
                    <CardTitle className="flex items-center gap-2 text-sm">
                      <Film className="size-4" />
                      Story
                      {panelStage === "generating" ? (
                        <Loader2 className="size-3.5 animate-spin text-muted-foreground ml-auto" />
                      ) : story && !story.error ? (
                        <Check className="size-3.5 text-emerald-400 ml-auto" />
                      ) : null}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {panelStage === "generating" ? (
                      <div className="space-y-2">
                        <Progress value={0} className="h-1 animate-pulse" />
                        <p className="text-xs text-muted-foreground">
                          Local LLM is crafting your video story…
                        </p>
                      </div>
                    ) : story ? (
                      <div className="space-y-3">
                        {story.title ? (
                          <div>
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-0.5">Title</div>
                            <p className="font-semibold">{story.title}</p>
                          </div>
                        ) : null}
                        {story.premise ? (
                          <div>
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-0.5">Premise</div>
                            <p className="text-xs leading-relaxed">{story.premise}</p>
                          </div>
                        ) : null}
                        {story.mood || story.location_hint ? (
                          <div className="flex flex-wrap gap-2">
                            {story.mood ? <Badge variant="secondary" className="text-xs">{story.mood}</Badge> : null}
                            {story.location_hint ? <Badge variant="outline" className="text-xs">{story.location_hint}</Badge> : null}
                          </div>
                        ) : null}
                        {story.themes?.length > 0 ? (
                          <div className="flex flex-wrap gap-1">
                            {story.themes.map((t) => (
                              <Badge key={t} variant="outline" className="text-[10px] border-border/40">{t}</Badge>
                            ))}
                          </div>
                        ) : null}

                        <Separator />

                        {/* Editable concept */}
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between">
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Scene Concept</div>
                            {conceptEdited ? <Badge variant="secondary" className="text-xs">edited</Badge> : null}
                          </div>
                          <Textarea
                            className="min-h-28 text-xs font-mono resize-y"
                            value={editableConcept}
                            onChange={(e) => { setEditableConcept(e.target.value); setConceptEdited(true); }}
                          />
                        </div>

                        {story.director_notes ? (
                          <div>
                            <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-0.5">Director Notes</div>
                            <p className="text-xs text-muted-foreground leading-relaxed">{story.director_notes}</p>
                          </div>
                        ) : null}

                        {/* Action buttons */}
                        <div className="flex gap-2 pt-1">
                          <Button
                            className="flex-1 gap-2"
                            onClick={() => void launchVideo()}
                            disabled={panelStage === "launching" || panelStage === "launched" || !editableConcept.trim()}
                          >
                            {panelStage === "launching" ? (
                              <><Loader2 className="size-4 animate-spin" />Launching…</>
                            ) : panelStage === "launched" ? (
                              <><Check className="size-4" />Launched!</>
                            ) : (
                              <><Clapperboard className="size-4" />Generate Video</>
                            )}
                          </Button>
                          <Button
                            variant="outline"
                            size="icon"
                            title="Regenerate story"
                            onClick={() => void generateStory()}
                            disabled={["generating","launching"].includes(panelStage)}
                          >
                            <RefreshCw className="size-4" />
                          </Button>
                        </div>

                        {story.error ? (
                          <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-200">
                            <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                            {story.error}
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                  </CardContent>
                </Card>
              ) : null}

              {/* Video launch result */}
              {videoResult && panelStage === "launched" ? (
                <Card className="border-emerald-500/30 bg-emerald-500/5">
                  <CardContent className="py-4 space-y-3">
                    <div className="flex items-center gap-2 text-emerald-400 font-medium text-sm">
                      <Play className="size-4" />
                      Video pipeline running
                    </div>
                    <div className="space-y-1 text-xs text-muted-foreground font-mono">
                      <div>Job ID: <span className="text-foreground">{videoResult.job_id}</span></div>
                      {videoResult.story_title ? (
                        <div>Story: <span className="text-foreground">{videoResult.story_title}</span></div>
                      ) : null}
                    </div>
                    <div className="flex gap-2">
                      <Link href={`/jobs`}>
                        <Button size="sm" variant="outline" className="gap-1.5">
                          <Clock className="size-3.5" />View Jobs
                        </Button>
                      </Link>
                      <Link href={`/create-scene?job_id=${encodeURIComponent(videoResult.job_id)}`}>
                        <Button size="sm" variant="secondary" className="gap-1.5">
                          <ScanSearch className="size-3.5" />Monitor in Create Scene
                        </Button>
                      </Link>
                    </div>
                  </CardContent>
                </Card>
              ) : null}

            </div>
          )}

          {/* Stats card */}
          {trends.length > 0 ? (
            <Card className="border-border/40 bg-card/30">
              <CardContent className="py-3">
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div>
                    <div className="text-lg font-bold tabular-nums">{trends.length}</div>
                    <div className="text-muted-foreground">Trends</div>
                  </div>
                  <div>
                    <div className="text-lg font-bold tabular-nums">
                      {new Set(trends.map(t => t.source)).size}
                    </div>
                    <div className="text-muted-foreground">Sources</div>
                  </div>
                  <div>
                    <div className="text-lg font-bold tabular-nums">
                      {autoMode?.runs_completed ?? 0}
                    </div>
                    <div className="text-muted-foreground">Auto runs</div>
                  </div>
                </div>
              </CardContent>
            </Card>
          ) : null}
        </div>
      </div>
    </div>
  );
}
