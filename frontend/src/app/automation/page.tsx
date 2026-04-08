"use client";

import { Activity, Clock, FolderOpen, Moon, Server } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader, StatusBadge } from "@/components/shared";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { api } from "@/lib/api";

type SettingsSummary = {
  performance_profile?: string;
  host?: string;
  port?: number;
  daemon_health_port?: number;
};

const WATCHED: { path: string; patterns: string[] }[] = [
  { path: "./output/renders", patterns: ["*.mkv", "*.mp4"] },
  { path: "./data/incoming", patterns: ["*.json", "*.yaml"] },
];

const SCHEDULED = [
  { name: "Nightly trend scan", next: "Today · 02:00 (local)" },
  { name: "Morning report digest", next: "Tomorrow · 08:30" },
  { name: "LoRA training queue", next: "Idle" },
];

const LOG_PLACEHOLDER = [
  "[03:12:01] Pipeline idle — awaiting trigger",
  "[02:45:22] Nightly run completed (mock)",
      "[02:44:58] Wan2GP health OK",
];

export default function AutomationPage() {
  const [settings, setSettings] = useState<SettingsSummary | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [daemonUp, setDaemonUp] = useState(false);

  const load = useCallback(async () => {
    setLoadError(null);
    try {
      const [s, healthRes] = await Promise.all([
        api.settings.get(),
        api.health().catch(() => null),
      ]);
      setSettings(s as SettingsSummary);
      setDaemonUp(
        healthRes != null &&
          typeof healthRes === "object" &&
          (healthRes as { status?: string }).status === "ok"
      );
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to load settings";
      setLoadError(msg);
      setDaemonUp(false);
      toast.error(msg);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const healthUrl =
    settings?.host && settings?.port
      ? `http://${settings.host}:${settings.port}/api/health`
      : "http://127.0.0.1:8003/api/health";

  return (
    <div className="space-y-8">
      <PageHeader
        title="Automation Hub"
        description="Nightly runs, watchers, and scheduled tasks for VideoForge."
      />

      {loadError ? (
        <p className="text-sm text-destructive">{loadError}</p>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="border-border/80 bg-card/50">
          <CardHeader className="flex flex-row items-start gap-3 space-y-0">
            <Moon className="mt-1 size-5 text-primary" />
            <div>
              <CardTitle>Nightly Run</CardTitle>
              <CardDescription>
                Full pipeline: trends → ideas → renders (profile-aware).
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="rounded-lg border border-border/60 bg-muted/20 p-3 font-mono text-xs leading-relaxed">
              <div className="flex flex-wrap gap-2">
                <span className="text-muted-foreground">performance_profile:</span>
                <StatusBadge
                  status={settings?.performance_profile ?? "unknown"}
                />
              </div>
              <Separator className="my-2" />
              <p>
                <span className="text-muted-foreground">API host:</span>{" "}
                {settings?.host ?? "—"}:{settings?.port ?? "—"}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                onClick={() =>
                  toast.message("Nightly run", {
                    description:
                      "Hook this button to your orchestrator / CLI nightly-run.",
                  })
                }
              >
                Start Nightly Run
              </Button>
              <Button type="button" variant="secondary" disabled>
                Stop
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card/50">
          <CardHeader className="flex flex-row items-start gap-3 space-y-0">
            <Activity className="mt-1 size-5 text-emerald-400" />
            <div>
              <CardTitle>Daemon Status</CardTitle>
              <CardDescription>Lightweight health probe for sidecar services.</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex items-center gap-3">
              <span
                className={`size-3 rounded-full ${daemonUp ? "bg-emerald-500 shadow-[0_0_12px_rgba(16,185,129,0.6)]" : "bg-red-500"}`}
                aria-hidden
              />
              <span className="font-medium text-foreground">
                {daemonUp ? "Running" : "Stopped"}
              </span>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Health endpoint</p>
              <code className="mt-1 block break-all rounded bg-muted/50 px-2 py-1 text-xs">
                {healthUrl}
              </code>
            </div>
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card/50">
          <CardHeader className="flex flex-row items-start gap-3 space-y-0">
            <FolderOpen className="mt-1 size-5 text-accent" />
            <div>
              <CardTitle>Folder Watcher</CardTitle>
              <CardDescription>Paths monitored for new assets and manifests.</CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <ul className="space-y-3">
              {WATCHED.map((w) => (
                <li
                  key={w.path}
                  className="rounded-md border border-border/60 bg-background/40 px-3 py-2"
                >
                  <p className="font-mono text-xs text-foreground">{w.path}</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {w.patterns.join(", ")}
                  </p>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card/50">
          <CardHeader className="flex flex-row items-start gap-3 space-y-0">
            <Clock className="mt-1 size-5 text-primary" />
            <div>
              <CardTitle>Scheduled Tasks</CardTitle>
              <CardDescription>Planner-driven jobs (placeholder schedule).</CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-border/60 rounded-md border border-border/60">
              {SCHEDULED.map((t) => (
                <li
                  key={t.name}
                  className="flex items-center justify-between gap-4 px-3 py-2 text-sm"
                >
                  <span>{t.name}</span>
                  <span className="shrink-0 font-mono text-xs text-muted-foreground">
                    {t.next}
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>

      <Card className="border-border/80 bg-card/50">
        <CardHeader className="flex flex-row items-start gap-3 space-y-0">
          <Server className="mt-1 size-5 text-muted-foreground" />
          <div>
            <CardTitle>Recent automation logs</CardTitle>
            <CardDescription>
              Stream from your worker / daemon when wired to the API.
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          <pre className="max-h-48 overflow-auto rounded-lg border border-border/60 bg-muted/20 p-4 font-mono text-xs leading-relaxed text-muted-foreground">
            {LOG_PLACEHOLDER.join("\n")}
          </pre>
        </CardContent>
      </Card>
    </div>
  );
}
