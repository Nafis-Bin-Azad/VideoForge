"use client";

import { format } from "date-fns";
import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { JsonViewer, PageHeader, StatusBadge } from "@/components/shared";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Progress, ProgressIndicator, ProgressTrack } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api } from "@/lib/api";
import type { JobDetail } from "@/lib/types";

type FilterKey = "all" | "running" | "queued" | "failed" | "completed";

function progressPercent(p: number): number {
  if (Number.isNaN(p)) return 0;
  if (p <= 1) return Math.round(p * 100);
  return Math.min(100, Math.round(p));
}

function truncateId(id: string): string {
  if (id.length <= 12) return id;
  return `${id.slice(0, 8)}…${id.slice(-4)}`;
}

export default function JobsPage() {
  const [jobs, setJobs] = useState<JobDetail[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<FilterKey>("all");
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [actionId, setActionId] = useState<string | null>(null);

  const fetchList = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, string> = { limit: "100" };
      if (filter !== "all") params.status = filter;
      const res = (await api.jobs.list(params)) as JobDetail[];
      setJobs(Array.isArray(res) ? res : []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load jobs.");
      setJobs([]);
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    void fetchList();
  }, [fetchList]);

  useEffect(() => {
    if (!autoRefresh) return;
    const t = window.setInterval(() => {
      void fetchList();
    }, 5000);
    return () => window.clearInterval(t);
  }, [autoRefresh, fetchList]);

  const openDetail = async (id: string) => {
    setSelectedId(id);
    setDetailLoading(true);
    try {
      const d = (await api.jobs.get(id)) as JobDetail;
      setDetail(d);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not load job.");
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  };

  const cancelJob = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setActionId(id);
    try {
      await api.jobs.cancel(id);
      toast.success("Job cancelled.");
      await fetchList();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Cancel failed.");
    } finally {
      setActionId(null);
    }
  };

  const retryJob = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setActionId(id);
    try {
      await api.jobs.retry(id);
      toast.success("Job requeued.");
      await fetchList();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Retry failed.");
    } finally {
      setActionId(null);
    }
  };

  const deleteJob = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setActionId(id);
    try {
      await api.jobs.delete(id);
      toast.success("Job removed.");
      if (selectedId === id) {
        setSelectedId(null);
        setDetail(null);
      }
      await fetchList();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Delete failed.");
    } finally {
      setActionId(null);
    }
  };

  const filterTabs = [
    { key: "all" as const, label: "All" },
    { key: "running" as const, label: "Running" },
    { key: "queued" as const, label: "Queued" },
    { key: "failed" as const, label: "Failed" },
    { key: "completed" as const, label: "Completed" },
  ] as const;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Job Queue"
        description="Monitor pipeline stages, progress, and failures."
      >
        <div className="flex items-center gap-2 rounded-lg border border-border px-3 py-2">
          <Switch
            checked={autoRefresh}
            onCheckedChange={(v) => setAutoRefresh(!!v)}
            id="auto-refresh"
          />
          <Label htmlFor="auto-refresh" className="text-sm font-normal">
            Auto-refresh (5s)
          </Label>
        </div>
      </PageHeader>

      <div className="flex flex-wrap gap-2">
        {filterTabs.map((tab) => (
          <Button
            key={tab.key}
            type="button"
            size="sm"
            variant={filter === tab.key ? "default" : "outline"}
            onClick={() => setFilter(tab.key)}
          >
            {tab.label}
          </Button>
        ))}
      </div>

      <div className="overflow-hidden rounded-lg border border-border">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Job ID</TableHead>
              <TableHead>Type</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Stage</TableHead>
              <TableHead className="w-[220px]">Progress</TableHead>
              <TableHead>Created</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              Array.from({ length: 6 }).map((_, i) => (
                <TableRow key={i}>
                  <TableCell colSpan={7}>
                    <Skeleton className="h-8 w-full" />
                  </TableCell>
                </TableRow>
              ))
            ) : jobs.length === 0 ? (
              <TableRow>
                <TableCell
                  colSpan={7}
                  className="py-12 text-center text-muted-foreground"
                >
                  No jobs match this filter.
                </TableCell>
              </TableRow>
            ) : (
              jobs.map((j) => {
                const pct = progressPercent(j.progress ?? 0);
                const st = (j.status ?? "").toLowerCase();
                const canCancel =
                  st === "running" ||
                  st === "queued" ||
                  st === "waiting_for_backend" ||
                  st === "retrying";
                const canRetry = st === "failed";
                const canDelete =
                  st === "completed" || st === "failed" || st === "cancelled";
                return (
                  <TableRow
                    key={j.job_id}
                    className="cursor-pointer"
                    onClick={() => void openDetail(j.job_id)}
                  >
                    <TableCell className="font-mono text-xs">
                      {truncateId(j.job_id)}
                    </TableCell>
                    <TableCell>{j.job_type}</TableCell>
                    <TableCell>
                      <StatusBadge status={j.status} />
                    </TableCell>
                    <TableCell className="max-w-[140px] truncate text-xs">
                      {j.current_stage}
                    </TableCell>
                    <TableCell>
                      <Progress value={pct} className="w-full max-w-[200px]">
                        <ProgressTrack>
                          <ProgressIndicator />
                        </ProgressTrack>
                      </Progress>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        {pct}%
                      </span>
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                      {j.created_at
                        ? format(new Date(j.created_at), "PPp")
                        : "—"}
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex justify-end gap-2">
                        {canCancel ? (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={actionId === j.job_id}
                            onClick={(e) => void cancelJob(j.job_id, e)}
                          >
                            {actionId === j.job_id ? (
                              <Loader2 className="size-4 animate-spin" />
                            ) : (
                              "Cancel"
                            )}
                          </Button>
                        ) : null}
                        {canRetry ? (
                          <Button
                            type="button"
                            size="sm"
                            disabled={actionId === j.job_id}
                            onClick={(e) => void retryJob(j.job_id, e)}
                          >
                            Retry
                          </Button>
                        ) : null}
                        {canDelete ? (
                          <Button
                            type="button"
                            size="sm"
                            variant="destructive"
                            disabled={actionId === j.job_id}
                            onClick={(e) => void deleteJob(j.job_id, e)}
                          >
                            {actionId === j.job_id ? (
                              <Loader2 className="size-4 animate-spin" />
                            ) : (
                              "Delete"
                            )}
                          </Button>
                        ) : null}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>

      <Dialog
        open={selectedId !== null}
        onOpenChange={(o) => {
          if (!o) {
            setSelectedId(null);
            setDetail(null);
          }
        }}
      >
        <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto border-border bg-card">
          <DialogHeader>
            <DialogTitle className="font-mono text-sm">
              {selectedId ? truncateId(selectedId) : "Job"}
            </DialogTitle>
          </DialogHeader>
          {detailLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-40 w-full" />
            </div>
          ) : detail ? (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-3 text-sm">
                <StatusBadge status={detail.status} />
                <span className="text-muted-foreground">{detail.job_type}</span>
                <span className="text-muted-foreground">
                  Stage: {detail.current_stage}
                </span>
              </div>
              <JsonViewer
                title="Parameters"
                data={detail.parameters ?? {}}
                defaultExpanded
              />
              <JsonViewer
                title="Stage results"
                data={detail.stages ?? []}
                defaultExpanded
              />
              {detail.error ? (
                <p className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
                  {detail.error}
                </p>
              ) : null}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">No detail loaded.</p>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
