"use client";

import { Copy, FileJson, Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import {
  EmptyState,
  JsonViewer,
  LoadingGrid,
  PageHeader,
  ServiceWarning,
} from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { api } from "@/lib/api";

function extractPlaceholders(json: unknown): string[] {
  const s = JSON.stringify(json);
  const re = /\{\{([^}]+)\}\}/g;
  const found = new Set<string>();
  let m: RegExpExecArray | null;
  while ((m = re.exec(s)) !== null) {
    found.add(m[1].trim());
  }
  return [...found].sort();
}

function getMetaDescription(data: Record<string, unknown>): string | undefined {
  const meta = data._meta;
  if (meta && typeof meta === "object" && meta !== null && "description" in meta) {
    const d = (meta as { description?: unknown }).description;
    return typeof d === "string" ? d : undefined;
  }
  return undefined;
}

export default function TemplatesPage() {
  const [names, setNames] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [open, setOpen] = useState(false);
  const [activeName, setActiveName] = useState<string | null>(null);
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [summaries, setSummaries] = useState<
    Record<string, { description?: string; placeholderCount: number }>
  >({});

  const refresh = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.settings.workflows();
      const list = res.templates ?? [];
      setNames(list);
      const metaEntries = await Promise.all(
        list.map(async (name) => {
          try {
            const data = await api.settings.workflow(name);
            return [
              name,
              {
                description: getMetaDescription(data),
                placeholderCount: extractPlaceholders(data).length,
              },
            ] as const;
          } catch {
            return [
              name,
              { description: undefined, placeholderCount: 0 },
            ] as const;
          }
        })
      );
      setSummaries(Object.fromEntries(metaEntries));
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to load templates";
      setLoadError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const openTemplate = async (name: string) => {
    setActiveName(name);
    setOpen(true);
    setDetail(null);
    setDetailError(null);
    setDetailLoading(true);
    try {
      const data = await api.settings.workflow(name);
      setDetail(data);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Could not load template";
      setDetailError(msg);
      toast.error(msg);
    } finally {
      setDetailLoading(false);
    }
  };

  const placeholders = useMemo(
    () => (detail ? extractPlaceholders(detail) : []),
    [detail]
  );

  const metaDescription =
    detail && activeName ? getMetaDescription(detail) : undefined;

  const copyJson = async () => {
    if (!detail) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify(detail, null, 2));
      toast.success("JSON copied");
    } catch {
      toast.error("Clipboard unavailable");
    }
  };

  return (
    <div className="space-y-8">
      <ServiceWarning />
      <PageHeader
        title="Generation Profiles"
        description="Wan2GP now runs directly from installed model profiles instead of workflow JSON templates."
      >
        <Button type="button" variant="outline" size="sm" onClick={() => void refresh()}>
          Refresh
        </Button>
      </PageHeader>

      {loading ? (
        <LoadingGrid className="py-12" />
      ) : loadError ? (
        <EmptyState
          icon={<FileJson className="size-12 opacity-50" />}
          title="Could not load workflows"
          description={loadError}
        />
      ) : names.length === 0 ? (
        <EmptyState
          icon={<FileJson className="size-12 opacity-50" />}
          title="Workflow templates retired"
                description="VideoForge now drives Wan2GP directly, so there are no legacy workflow JSON templates to manage here."
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {names.map((name) => (
            <button
              key={name}
              type="button"
              onClick={() => void openTemplate(name)}
              className="text-left transition hover:opacity-95"
            >
              <Card className="h-full border-border/80 bg-gradient-to-br from-card/90 to-card/40 hover:border-primary/40">
                <CardHeader>
                  <CardTitle className="font-mono text-base">{name}</CardTitle>
                  <CardDescription className="line-clamp-3">
                    {summaries[name]?.description ??
                      "Legacy workflow template entry."}
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-wrap gap-2">
                  <Badge variant="secondary" className="text-xs">
                    {summaries[name]?.placeholderCount ?? "—"} vars
                  </Badge>
                  <Badge variant="outline" className="text-xs">
                    Legacy
                  </Badge>
                </CardContent>
              </Card>
            </button>
          ))}
        </div>
      )}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90vh] max-w-3xl gap-0 overflow-hidden p-0">
          <DialogHeader className="border-b border-border px-6 py-4">
            <DialogTitle className="font-mono text-lg">
              {activeName ?? "Template"}
            </DialogTitle>
            {metaDescription ? (
              <p className="pt-1 text-sm text-muted-foreground">{metaDescription}</p>
            ) : null}
          </DialogHeader>
          <ScrollArea className="max-h-[calc(90vh-8rem)] px-6 py-4">
            {detailLoading ? (
              <div className="flex items-center gap-2 py-12 text-muted-foreground">
                <Loader2 className="size-5 animate-spin" />
                Loading template…
              </div>
            ) : detailError ? (
              <p className="text-sm text-destructive">{detailError}</p>
            ) : detail ? (
              <div className="space-y-4">
                <div>
                  <p className="mb-2 text-sm font-medium">Variables</p>
                  <div className="flex flex-wrap gap-2">
                    {placeholders.length ? (
                      placeholders.map((p) => (
                        <Badge key={p} variant="outline" className="font-mono text-xs">
                          {`{{${p}}}`}
                        </Badge>
                      ))
                    ) : (
                      <span className="text-sm text-muted-foreground">
                        No {"{{placeholders}}"} detected
                      </span>
                    )}
                  </div>
                </div>
                <Button type="button" size="sm" variant="secondary" onClick={copyJson}>
                  <Copy className="mr-2 size-4" />
                  Copy JSON
                </Button>
                <JsonViewer data={detail} title="Full template" defaultExpanded />
              </div>
            ) : null}
          </ScrollArea>
        </DialogContent>
      </Dialog>
    </div>
  );
}
