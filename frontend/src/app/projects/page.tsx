"use client";

import {
  Calendar, Check, CheckCircle2, Clock, Film, FolderOpen,
  Image as ImageIcon, Loader2, RefreshCw, Video, XCircle,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, LoadingGrid, PageHeader, StatusBadge } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card, CardContent, CardFooter, CardHeader, CardTitle,
} from "@/components/ui/card";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { ProjectSummary } from "@/lib/types";

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s > 0 ? `${m}m ${s}s` : `${m}m`;
}

function formatDate(iso: string): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      month: "short", day: "numeric", year: "numeric",
      hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function StatusIcon({ status }: { status: string }) {
  if (status === "completed") return <CheckCircle2 className="size-3.5 text-green-500" />;
  if (status === "failed" || status === "cancelled") return <XCircle className="size-3.5 text-red-500" />;
  return <Clock className="size-3.5 text-yellow-500" />;
}

export default function ProjectsPage() {
  const [items, setItems] = useState<ProjectSummary[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.pipeline.projects();
      setItems(res.projects ?? []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load projects.");
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openFolder = async (jobId: string) => {
    try {
      await api.pipeline.revealOutput(jobId);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not open folder");
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Pipeline Output Browser"
        description="Browse all generated scene runs — inspect inputs, stills, clips, and final videos."
      >
        <Button size="sm" variant="outline" onClick={() => void load()} disabled={loading}>
          <RefreshCw className={cn("mr-2 size-4", loading && "animate-spin")} />
          Refresh
        </Button>
      </PageHeader>

      {loading ? (
        <LoadingGrid count={6} columns={3} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Film />}
          title="No pipeline runs yet"
          description="Generate a scene from Create Scene to see it here."
          action={
            <Link href="/create-scene">
              <Button>
                <Video className="mr-2 size-4" />
                Create Scene
              </Button>
            </Link>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((p) => (
            <Card
              key={p.job_id || p.folder_name}
              className="group flex flex-col border-border/80 bg-card/80 shadow-sm transition hover:border-primary/40 hover:shadow-md"
            >
              {/* Thumbnail */}
              <div className="relative aspect-video w-full overflow-hidden rounded-t-lg bg-muted/40">
                {p.thumbnail_url ? (
                  <img
                    src={p.thumbnail_url}
                    alt={p.scene_slug}
                    className="h-full w-full object-cover transition group-hover:scale-105"
                  />
                ) : (
                  <div className="flex h-full items-center justify-center">
                    <ImageIcon className="size-10 text-muted-foreground/30" />
                  </div>
                )}
                <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/60 to-transparent p-2">
                  <p className="truncate text-xs font-medium text-white/90">{p.scene_slug}</p>
                </div>
                <div className="absolute right-2 top-2">
                  <Badge
                    variant={p.status === "completed" ? "default" : p.status === "failed" ? "destructive" : "secondary"}
                    className="gap-1 text-[10px] capitalize"
                  >
                    <StatusIcon status={p.status} />
                    {p.status}
                  </Badge>
                </div>
              </div>

              <CardHeader className="pb-2 pt-3">
                <CardTitle className="line-clamp-2 text-sm font-semibold leading-snug">
                  {p.scene_slug.replace(/_/g, " ")}
                </CardTitle>
              </CardHeader>

              <CardContent className="flex-1 space-y-2 pb-3">
                <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                  {p.clips_count > 0 && (
                    <span className="flex items-center gap-1">
                      <Film className="size-3" />
                      {p.clips_count} clip{p.clips_count !== 1 ? "s" : ""}
                    </span>
                  )}
                  {p.total_seconds > 0 && (
                    <span className="flex items-center gap-1">
                      <Clock className="size-3" />
                      {formatDuration(p.total_seconds)}
                    </span>
                  )}
                  {p.has_final_video && (
                    <span className="flex items-center gap-1 text-green-600">
                      <Check className="size-3" />
                      Final video
                    </span>
                  )}
                </div>
                {p.created_at && (
                  <div className="flex items-center gap-1 text-xs text-muted-foreground">
                    <Calendar className="size-3" />
                    {formatDate(p.created_at)}
                  </div>
                )}
              </CardContent>

              <CardFooter className="gap-2 border-t border-border/50 pt-3">
                {p.job_id && (
                  <Link href={`/projects/${p.job_id}`} className="flex-1">
                    <Button size="sm" variant="default" className="w-full gap-1.5">
                      <Film className="size-3.5" />
                      View Details
                    </Button>
                  </Link>
                )}
                {p.job_id && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5"
                    title="Open in File Explorer"
                    onClick={() => void openFolder(p.job_id)}
                  >
                    <FolderOpen className="size-3.5" />
                  </Button>
                )}
              </CardFooter>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
