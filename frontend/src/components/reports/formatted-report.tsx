"use client";

import { ScoreBar } from "@/components/shared";
import { Badge } from "@/components/ui/badge";

export function FormattedReport({ data }: { data: Record<string, unknown> }) {
  const trends = data.trends as Record<string, unknown> | undefined;
  const concepts = data.generated_concepts as
    | Array<Record<string, unknown>>
    | undefined;
  const outputs = data.output_files as Array<Record<string, unknown>> | undefined;
  const failures = data.failures as Array<Record<string, unknown>> | undefined;
  const query = data.query as string | undefined;
  const topClusters = data.top_clusters as unknown[] | undefined;
  const insights = data.insights as unknown[] | undefined;

  if (trends || concepts) {
    return (
      <div className="space-y-6">
        {trends ? (
          <section>
            <h3 className="mb-2 text-sm font-semibold text-foreground">Trends</h3>
            <div className="grid gap-2 rounded-lg border border-border/60 bg-muted/15 p-3 text-sm">
              <p>
                <span className="text-muted-foreground">Scanned:</span>{" "}
                {String(trends.total_scanned ?? "—")}
              </p>
              <p>
                <span className="text-muted-foreground">Clusters:</span>{" "}
                {String(trends.total_clusters ?? "—")}
              </p>
              {Array.isArray(trends.top_topics) && trends.top_topics.length ? (
                <ul className="list-inside list-disc text-muted-foreground">
                  {(trends.top_topics as { title?: string }[])
                    .slice(0, 8)
                    .map((t, i) => (
                      <li key={i}>{t.title ?? JSON.stringify(t)}</li>
                    ))}
                </ul>
              ) : null}
            </div>
          </section>
        ) : null}
        {concepts?.length ? (
          <section>
            <h3 className="mb-2 text-sm font-semibold text-foreground">Concepts</h3>
            <ul className="space-y-2">
              {concepts.map((c, i) => (
                <li
                  key={i}
                  className="rounded-lg border border-border/60 bg-background/40 p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">
                      {String(c.title ?? c.concept_id ?? "Concept")}
                    </span>
                    {typeof c.overall_score === "number" ? (
                      <ScoreBar label="Score" value={c.overall_score} maxValue={10} />
                    ) : null}
                  </div>
                  {c.selected ? (
                    <Badge className="mt-2" variant="secondary">
                      Selected
                    </Badge>
                  ) : null}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {outputs?.length ? (
          <section>
            <h3 className="mb-2 text-sm font-semibold text-foreground">Outputs</h3>
            <ul className="space-y-1 font-mono text-xs">
              {outputs.map((o, i) => (
                <li key={i} className="truncate text-muted-foreground">
                  {String(o.path)} · {String(o.file_type ?? "")}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {failures?.length ? (
          <section>
            <h3 className="mb-2 text-sm font-semibold text-destructive">Failures</h3>
            <ul className="space-y-2 text-sm">
              {failures.map((f, i) => (
                <li
                  key={i}
                  className="rounded border border-destructive/30 bg-destructive/5 px-2 py-1"
                >
                  <span className="font-medium">{String(f.stage)}</span>:{" "}
                  {String(f.error ?? "")}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    );
  }

  if (query !== undefined || topClusters || insights) {
    return (
      <div className="space-y-4 text-sm">
        {query ? (
          <p>
            <span className="text-muted-foreground">Query:</span> {query}
          </p>
        ) : null}
        {topClusters?.length ? (
          <div>
            <h3 className="mb-1 font-semibold">Clusters</h3>
            <pre className="max-h-40 overflow-auto rounded bg-muted/30 p-2 text-xs">
              {JSON.stringify(topClusters, null, 2)}
            </pre>
          </div>
        ) : null}
        {insights?.length ? (
          <div>
            <h3 className="mb-1 font-semibold">Insights</h3>
            <pre className="max-h-40 overflow-auto rounded bg-muted/30 p-2 text-xs">
              {JSON.stringify(insights, null, 2)}
            </pre>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <p className="text-sm text-muted-foreground">
      No structured fields matched this report type. Use JSON or raw tabs.
    </p>
  );
}

export function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}
