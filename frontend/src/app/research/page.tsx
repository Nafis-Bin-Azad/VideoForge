"use client";

import { BookOpen, ExternalLink, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { JsonViewer, PageHeader } from "@/components/shared";
import type { ResearchPayload } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";

function extractFindings(summary: string): string[] {
  const lines = summary.split(/\n+/).map((l) => l.trim()).filter(Boolean);
  const findings = lines.filter(
    (l) =>
      /^[-•*]\s/.test(l) ||
      /^\d+[.)]\s/.test(l) ||
      l.length < 200
  );
  return findings.length ? findings.slice(0, 12) : [summary.slice(0, 400)];
}

export default function ResearchPage() {
  const [query, setQuery] = useState("");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [result, setResult] = useState<ResearchPayload | null>(null);

  useEffect(() => {
    if (!loading) return;
    setProgress(12);
    const t = setInterval(() => {
      setProgress((p) => (p >= 92 ? 92 : p + 7));
    }, 320);
    return () => clearInterval(t);
  }, [loading]);

  const findings = useMemo(
    () => (result ? extractFindings(result.summary) : []),
    [result]
  );

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setLoading(true);
    setProgress(0);
    setResult(null);
    try {
      const combined = notes.trim()
        ? `${q}\n\nContext / notes:\n${notes.trim()}`
        : q;
      const data = (await api.research.topic(combined)) as ResearchPayload;
      setResult(data);
      setProgress(100);
    } catch (err) {
      setProgress(0);
      setResult({
        query: q,
        total_sources: 0,
        summary:
          err instanceof Error
            ? `Research failed: ${err.message}`
            : "Research failed.",
        sources: [],
      });
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Deep Research"
        description="Synthesize web signals into video-ready insight."
      />

      <form onSubmit={onSubmit} className="space-y-4 max-w-3xl">
        <div className="space-y-2">
          <Label htmlFor="q">Topic</Label>
          <Input
            id="q"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. rising manhwa adaptations, VTuber drama arcs..."
            className="bg-card"
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="notes">Notes (optional)</Label>
          <Textarea
            id="notes"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Angle, audience, or constraints..."
            rows={4}
            className="resize-y bg-card"
          />
        </div>
        <Button type="submit" disabled={loading || !query.trim()} className="gap-2">
          {loading ? (
            <>
              <Search className="size-4 animate-pulse" />
              Researching…
            </>
          ) : (
            <>
              <Search className="size-4" />
              Research
            </>
          )}
        </Button>
      </form>

      {loading ? (
        <div className="max-w-3xl space-y-4">
          <Progress value={progress} className="h-2" />
          <div className="grid gap-3">
            <Skeleton className="h-24 w-full rounded-xl" />
            <Skeleton className="h-32 w-full rounded-xl" />
            <Skeleton className="h-40 w-full rounded-xl" />
          </div>
        </div>
      ) : null}

      {result && !loading ? (
        <div className="space-y-6">
          <Card className="border-primary/20 bg-gradient-to-br from-card to-muted/20">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-lg">
                <BookOpen className="size-5 text-primary" />
                Insight summary
              </CardTitle>
              <CardDescription>
                {result.total_sources} sources aggregated
                {result.expanded_queries?.length
                  ? ` · ${result.expanded_queries.length} query expansions`
                  : ""}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-foreground">
                {result.summary}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Key findings</CardTitle>
              <CardDescription>Parsed highlights from the synthesis</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="list-inside list-disc space-y-2 text-sm text-muted-foreground">
                {findings.map((line, i) => (
                  <li key={i} className="leading-relaxed">
                    {line.replace(/^[-•*]\s*/, "").replace(/^\d+[.)]\s*/, "")}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Cited sources</CardTitle>
              <CardDescription>Ranked by retrieval score</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 sm:grid-cols-2">
              {result.sources?.length ? (
                result.sources.map((s, i) => (
                  <div
                    key={`${s.url}-${i}`}
                    className="rounded-lg border border-border/80 bg-muted/20 p-3"
                  >
                    <div className="mb-2 flex items-start justify-between gap-2">
                      <p className="line-clamp-2 text-sm font-medium leading-snug">
                        {s.title || "Untitled"}
                      </p>
                      <Badge variant="outline" className="shrink-0 tabular-nums">
                        {typeof s.score === "number" ? s.score.toFixed(2) : "—"}
                      </Badge>
                    </div>
                    {s.url ? (
                      <a
                        href={s.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                      >
                        Open
                        <ExternalLink className="size-3" />
                      </a>
                    ) : (
                      <span className="text-xs text-muted-foreground">
                        No URL
                      </span>
                    )}
                  </div>
                ))
              ) : (
                <p className="text-sm text-muted-foreground">No sources returned.</p>
              )}
            </CardContent>
          </Card>

          <JsonViewer data={result} title="Raw response" defaultExpanded />
        </div>
      ) : null}
    </div>
  );
}
