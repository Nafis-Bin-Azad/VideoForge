"use client";

import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/shared";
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { StoryCommitteeResult } from "@/lib/types";
import { cn } from "@/lib/utils";

const STEPS = [
  { id: "synth", label: "Synthesizer", sub: "Insight brief" },
  { id: "writer", label: "Writer", sub: "Concept drafts" },
  { id: "critic", label: "Critic", sub: "Narrative review" },
  { id: "judges", label: "Judges", sub: "Audience & feasibility" },
  { id: "selector", label: "Selector", sub: "Final pick" },
] as const;

function collectRole(
  result: StoryCommitteeResult | null,
  pred: (r: string) => boolean
): string {
  if (!result?.evaluations?.length) return "";
  const chunks: string[] = [];
  for (const rep of result.evaluations) {
    for (const ev of rep.evaluations ?? []) {
      if (pred(String(ev.role))) {
        if (ev.reasoning) chunks.push(ev.reasoning);
      }
    }
  }
  return chunks.slice(0, 4).join("\n\n");
}

function labelize(key: string): string {
  return key
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

export default function StoryLabPage() {
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<StoryCommitteeResult | null>(null);
  const [overrideId, setOverrideId] = useState<string | null>(null);
  const [openStep, setOpenStep] = useState<string | null>("selector");

  const concepts = result?.concepts ?? [];
  const effectiveSelected =
    concepts.find((c) => c.concept_id === overrideId) ??
    result?.selected_concept ??
    null;

  const scoreKeys = useMemo(() => {
    const first = concepts[0]?.scores as unknown as
      | Record<string, number>
      | undefined;
    if (!first) return [] as string[];
    return Object.keys(first).filter((k) => typeof first[k] === "number");
  }, [concepts]);

  async function runCommittee() {
    setLoading(true);
    try {
      const res = (await api.ideas.generate({
        user_idea: null,
        num_concepts: 4,
        auto_select: true,
      })) as StoryCommitteeResult;
      setResult(res);
      setOverrideId(res.selected_concept?.concept_id ?? null);
      toast.success("Committee run finished.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Committee run failed.");
      setResult(null);
    } finally {
      setLoading(false);
    }
  }

  function stepBody(id: (typeof STEPS)[number]["id"]): string {
    if (!result) return "";
    if (id === "synth") {
      return collectRole(result, (r) => r.includes("synth")) ||
        "Research signals were fused into a single insight brief to guide the writer.";
    }
    if (id === "writer") {
      return concepts.map((c) => `• ${c.title}`).join("\n") || "No concepts.";
    }
    if (id === "critic") {
      return (
        collectRole(result, (r) => r.includes("critic")) ||
        "Critic pass scores narrative risk and clarity."
      );
    }
    if (id === "judges") {
      const a = collectRole(result, (r) => r.includes("audience"));
      const f = collectRole(result, (r) => r.includes("feasibility"));
      return [a && `Audience:\n${a}`, f && `Feasibility:\n${f}`]
        .filter(Boolean)
        .join("\n\n") || "Judges weigh market fit and production load.";
    }
    return result.selection_reasoning || "Awaiting selection reasoning.";
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Story Committee Lab"
        description="Inspect each gate in the committee and compare scored concepts."
      >
        <Button
          type="button"
          variant="secondary"
          className="gap-2"
          disabled={loading}
          onClick={() => void runCommittee()}
        >
          <RefreshCw className={cn("size-4", loading && "animate-spin")} />
          Re-run
        </Button>
      </PageHeader>

      {loading && !result ? (
        <div className="space-y-4">
          <Skeleton className="h-24 w-full rounded-xl" />
          <Skeleton className="h-48 w-full rounded-xl" />
        </div>
      ) : null}

      {result ? (
        <>
          <div className="overflow-x-auto pb-2">
            <div className="flex min-w-[900px] gap-3">
              {STEPS.map((s, i) => (
                <div key={s.id} className="relative flex min-w-[160px] flex-1 flex-col">
                  {i > 0 ? (
                    <span
                      className="pointer-events-none absolute -left-2 top-10 hidden h-px w-3 bg-gradient-to-r from-transparent to-border md:block"
                      aria-hidden
                    />
                  ) : null}
                  <Card className="h-full min-w-0 flex-1 border-border/80">
                    <CardHeader className="pb-2">
                      <CardTitle className="text-sm">{s.label}</CardTitle>
                      <CardDescription>{s.sub}</CardDescription>
                    </CardHeader>
                    <CardContent>
                      <button
                        type="button"
                        className="flex w-full items-center gap-2 text-left text-xs text-muted-foreground hover:text-foreground"
                        onClick={() =>
                          setOpenStep((v) => (v === s.id ? null : s.id))
                        }
                      >
                        {openStep === s.id ? (
                          <ChevronDown className="size-4 shrink-0" />
                        ) : (
                          <ChevronRight className="size-4 shrink-0" />
                        )}
                        {openStep === s.id ? "Hide output" : "Show output"}
                      </button>
                      {openStep === s.id ? (
                        <p className="mt-3 max-h-48 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-foreground">
                          {stepBody(s.id)}
                        </p>
                      ) : null}
                    </CardContent>
                  </Card>
                </div>
              ))}
            </div>
          </div>

          <Card>
            <CardHeader className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <CardTitle className="text-base">Score comparison</CardTitle>
                <CardDescription>
                  Rows are concepts; columns are committee score dimensions
                </CardDescription>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm text-muted-foreground">
                  Override selection
                </span>
                <Select
                  value={overrideId ?? ""}
                  onValueChange={(v) => setOverrideId(v ? v : null)}
                >
                  <SelectTrigger className="w-[220px]">
                    <SelectValue placeholder="Pick concept" />
                  </SelectTrigger>
                  <SelectContent>
                    {concepts.map((c) => (
                      <SelectItem key={c.concept_id} value={c.concept_id}>
                        {c.title}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full min-w-[640px] border-collapse text-sm">
                <thead>
                  <tr className="border-b border-border text-left">
                    <th className="py-2 pr-3 font-medium">Concept</th>
                    {scoreKeys.map((k) => (
                      <th key={k} className="px-2 py-2 font-normal text-muted-foreground">
                        {labelize(k)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {concepts.map((c) => {
                    const sel =
                      effectiveSelected?.concept_id === c.concept_id;
                    return (
                      <tr
                        key={c.concept_id}
                        className={cn(
                          "border-b border-border/60",
                          sel && "bg-primary/10"
                        )}
                      >
                        <td className="py-2 pr-3 align-top">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{c.title}</span>
                            {sel ? (
                              <Badge variant="default" className="text-[10px]">
                                Selected
                              </Badge>
                            ) : null}
                          </div>
                        </td>
                        {scoreKeys.map((k) => {
                          const v = (
                            c.scores as unknown as Record<string, number>
                          )[k];
                          return (
                            <td key={k} className="px-2 py-2 tabular-nums text-muted-foreground">
                              {typeof v === "number" ? v.toFixed(1) : "—"}
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </>
      ) : !loading ? (
        <Card className="border-dashed">
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            Run the committee to synthesize concepts, critiques, and a final pick.
            <div className="mt-4">
              <Button type="button" onClick={() => void runCommittee()}>
                Run committee
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
