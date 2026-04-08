"use client";

import {
  Activity,
  BarChart3,
  FolderPlus,
  Loader2,
  Moon,
  Play,
  RefreshCw,
  ScanSearch,
  TrendingUp,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { StatusBadge } from "@/components/shared";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import type { JobDetail } from "@/lib/types";
import { cn } from "@/lib/utils";

const ACTIVE = new Set([
  "queued",
  "running",
  "waiting_for_backend",
  "retrying",
]);

const QUICK_ACTIONS: {
  label: string;
  desc: string;
  href: string;
  Icon: LucideIcon;
  iconClass: string;
}[] = [
  {
    label: "Scan Trends",
    desc: "Pull fresh clusters from sources",
    href: "/trends",
    Icon: ScanSearch,
    iconClass: "text-primary",
  },
  {
    label: "New Project",
    desc: "Plan and produce a series",
    href: "/projects",
    Icon: FolderPlus,
    iconClass: "text-accent",
  },
  {
    label: "Start Nightly Run",
    desc: "Overnight automation flows",
    href: "/automation",
    Icon: Moon,
    iconClass: "text-chart-3",
  },
  {
    label: "View Reports",
    desc: "Morning briefs and exports",
    href: "/reports",
    Icon: BarChart3,
    iconClass: "text-chart-4",
  },
];

function isToday(iso: string | null): boolean {
  if (!iso) return false;
  const d = new Date(iso);
  const t = new Date();
  return (
    d.getFullYear() === t.getFullYear() &&
    d.getMonth() === t.getMonth() &&
    d.getDate() === t.getDate()
  );
}

export default function DashboardPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const [wangpOk, setWangpOk] = useState<boolean | null>(null);
  const [lastChecked, setLastChecked] = useState<Date | null>(null);
  const [startingBackend, setStartingBackend] = useState(false);
  const [activeJobs, setActiveJobs] = useState(0);
  const [completedToday, setCompletedToday] = useState(0);
  const [trendingTopics, setTrendingTopics] = useState(0);
  const [totalProjects, setTotalProjects] = useState(0);
  const [recentJobs, setRecentJobs] = useState<JobDetail[]>([]);

  const load = useCallback(async () => {
    setLoading(true);

    let healthRes: { status: string } | null = null;
    let wangpRes: unknown = null;
    let jobsRes: unknown = [];
    let projectsRes: unknown = [];
    let healthSummary: unknown = null;
    let trendsRes: unknown = null;

    try {
      [healthRes, wangpRes, jobsRes, projectsRes, healthSummary, trendsRes] =
        await Promise.all([
          api.health().catch(() => null),
          api.generation.wangpHealth().catch(() => null),
          api.jobs.list({ limit: "40" }).catch(() => []),
          api.projects.list().catch(() => []),
          api.settings.healthSummary().catch(() => null),
          api.trends.sources().catch(() => null),
        ]);
    } catch {
      // individual catches above handle errors; this is a safety net
    }

    // Always set API status — never leave it as null after load
    setApiOk(healthRes?.status === "ok");
    setWangpOk(
      wangpRes != null &&
        typeof wangpRes === "object" &&
        "healthy" in wangpRes
        ? Boolean((wangpRes as { healthy: boolean }).healthy)
        : false
    );

    if (
      healthSummary != null &&
      typeof healthSummary === "object" &&
      (healthSummary as Record<string, unknown>).first_run
    ) {
      router.push("/setup");
      setLoading(false);
      return;
    }

    const jobs = Array.isArray(jobsRes) ? (jobsRes as JobDetail[]) : [];
    setActiveJobs(jobs.filter((j) => ACTIVE.has(j.status)).length);
    setCompletedToday(
      jobs.filter(
        (j) =>
          (j.status === "completed" || j.status === "partially_completed") &&
          isToday(j.completed_at)
      ).length
    );
    setRecentJobs(jobs.slice(0, 8));
    setTotalProjects(Array.isArray(projectsRes) ? projectsRes.length : 0);
    const sources = trendsRes != null && typeof trendsRes === "object"
      ? (trendsRes as { sources?: string[] }).sources ?? []
      : [];
    setTrendingTopics(sources.length);
    setLastChecked(new Date());

    setLoading(false);
  }, [router]);

  const startBackend = useCallback(async () => {
    setStartingBackend(true);
    try {
      const res = await fetch("/api/start-backend", { method: "POST" });
      const data = (await res.json()) as { status: string; message?: string };
      if (data.status === "error") {
        toast.error(`Could not start backend: ${data.message ?? "unknown error"}`);
        return;
      }
      if (data.status === "already_running") {
        toast.info("Backend is already running — refreshing…");
        await load();
        return;
      }
      toast.info("Backend starting… waiting for it to be ready");
      const deadline = Date.now() + 30_000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2_000));
        try {
          const health = await fetch("/api/health");
          if (health.ok) {
            toast.success("Backend is online");
            await load();
            return;
          }
        } catch { /* still starting */ }
      }
      toast.warning("Backend did not respond within 30 s — try refreshing manually");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to start backend");
    } finally {
      setStartingBackend(false);
    }
  }, [load]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = setInterval(() => void load(), 30_000);
    return () => clearInterval(id);
  }, [autoRefresh, load]);

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
          <p className="text-muted-foreground">
            Pipeline health, activity, and quick entry points.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-2">
            <span className="text-sm text-muted-foreground">Auto-refresh</span>
            <Switch checked={autoRefresh} onCheckedChange={setAutoRefresh} />
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="gap-2"
            onClick={() => void load()}
          >
            <RefreshCw className="size-4" />
            Refresh
          </Button>
        </div>
      </div>

      {apiOk === false && !loading && (
        <div className="flex flex-col gap-3 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2 text-sm text-red-400">
            <Activity className="mt-0.5 size-4 shrink-0" />
            <span>
              <strong>Backend offline.</strong> Use the button or run{" "}
              <code className="rounded bg-red-500/20 px-1 font-mono text-xs">
                npm run dev
              </code>{" "}
              from the{" "}
              <code className="rounded bg-red-500/20 px-1 font-mono text-xs">
                frontend
              </code>{" "}
              folder — it starts both API and UI automatically.
            </span>
          </div>
          <Button
            size="sm"
            className="shrink-0"
            onClick={() => void startBackend()}
            disabled={startingBackend}
          >
            {startingBackend ? (
              <Loader2 className="mr-1.5 size-3.5 animate-spin" />
            ) : (
              <Play className="mr-1.5 size-3.5" />
            )}
            {startingBackend ? "Starting…" : "Start Backend"}
          </Button>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <Card className="border-border/80 bg-card/80">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">API</CardTitle>
            <CardDescription>
              Forge backend
              {lastChecked && !loading && (
                <span className="ml-2 text-[11px] text-muted-foreground/60">
                  · checked {lastChecked.toLocaleTimeString()}
                </span>
              )}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Skeleton className="h-8 w-24" />
            ) : apiOk === true ? (
              <StatusBadge status="success" />
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-red-500/15 px-3 py-1 text-xs font-medium text-red-400">
                <span className="size-1.5 rounded-full bg-red-400" />
                Offline
              </span>
            )}
          </CardContent>
        </Card>
        <Card className="border-border/80 bg-card/80">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Wan2GP</CardTitle>
            <CardDescription>Generation engine</CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Skeleton className="h-8 w-24" />
            ) : wangpOk === true ? (
              <StatusBadge status="success" />
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-500/15 px-3 py-1 text-xs font-medium text-amber-400">
                <span className="size-1.5 rounded-full bg-amber-400" />
                Offline
              </span>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          {
            label: "Active Jobs",
            value: activeJobs,
            icon: Activity,
            hint: "Queued or running",
          },
          {
            label: "Completed Today",
            value: completedToday,
            icon: BarChart3,
            hint: "Finished runs today",
          },
          {
            label: "Trending Topics",
            value: trendingTopics,
            icon: TrendingUp,
            hint: "Latest scan clusters",
          },
          {
            label: "Total Projects",
            value: totalProjects,
            icon: FolderPlus,
            hint: "Saved projects",
          },
        ].map(({ label, value, icon: Icon, hint }) => (
          <Card key={label} className="overflow-hidden border-border/80">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                {label}
              </CardTitle>
              <Icon className="size-4 text-primary/80" />
            </CardHeader>
            <CardContent>
              {loading ? (
                <Skeleton className="h-9 w-16" />
              ) : (
                <p className="text-3xl font-bold tabular-nums text-foreground">
                  {value}
                </p>
              )}
              <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Quick Actions</CardTitle>
            <CardDescription>Jump into the forge workflow</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-2">
            {QUICK_ACTIONS.map(({ label, desc, href, Icon, iconClass }) => (
              <Button
                key={href}
                type="button"
                variant="secondary"
                className="h-auto justify-start gap-3 py-3"
                onClick={() => router.push(href)}
              >
                <Icon className={cn("size-5 shrink-0", iconClass)} />
                <span className="text-left">
                  <span className="block font-medium">{label}</span>
                  <span className="text-xs font-normal text-muted-foreground">
                    {desc}
                  </span>
                </span>
              </Button>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Recent Activity</CardTitle>
            <CardDescription>Latest jobs from the queue</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {loading ? (
              <>
                <Skeleton className="h-14 w-full" />
                <Skeleton className="h-14 w-full" />
                <Skeleton className="h-14 w-full" />
              </>
            ) : recentJobs.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No jobs yet. Start a trend scan or enqueue work from Automation.
              </p>
            ) : (
              recentJobs.map((j) => (
                <Link
                  key={j.job_id}
                  href={`/jobs`}
                  className="flex items-center justify-between rounded-lg border border-border/60 bg-muted/20 px-3 py-2 transition-colors hover:bg-muted/40"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{j.job_type}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {j.current_stage}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <StatusBadge status={j.status} />
                    <span className="text-[10px] text-muted-foreground">
                      {new Date(j.created_at).toLocaleString()}
                    </span>
                  </div>
                </Link>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
