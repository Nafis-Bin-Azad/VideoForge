"use client";

import { Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { PageHeader, ScoreBar } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { ConceptCandidate, StoryCommitteeResult } from "@/lib/types";

function labelize(key: string): string {
  return key
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

export default function IdeasPage() {
  const router = useRouter();
  const [userIdea, setUserIdea] = useState("");
  const [numConcepts, setNumConcepts] = useState("3");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<StoryCommitteeResult | null>(null);

  async function generate() {
    setLoading(true);
    try {
      const res = (await api.ideas.generate({
        user_idea: userIdea.trim() || null,
        num_concepts: Number(numConcepts),
        auto_select: true,
      })) as StoryCommitteeResult;
      setResult(res);
      toast.success("Concepts generated.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Generation failed.");
      setResult(null);
    } finally {
      setLoading(false);
    }
  }

  function selectForProject(c: ConceptCandidate) {
    const params = new URLSearchParams({
      title: c.title,
      concept: c.concept_id,
    });
    router.push(`/projects?${params.toString()}`);
    toast.message("Opening projects", {
      description: `Prefilled selection for “${c.title}”.`,
    });
  }

  const concepts = result?.concepts ?? [];

  return (
    <div className="space-y-8">
      <PageHeader
        title="Ideas"
        description="Story committee output: scored video concepts from your brief."
      >
        <Button
          type="button"
          className="gap-2"
          disabled={loading}
          onClick={() => void generate()}
        >
          <Sparkles className="size-4" />
          Generate Ideas
        </Button>
      </PageHeader>

      <Card className="max-w-2xl">
        <CardHeader>
          <CardTitle className="text-base">Parameters</CardTitle>
          <CardDescription>Optional seed idea and concept count</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="seed">Your idea (optional)</Label>
            <Textarea
              id="seed"
              rows={4}
              value={userIdea}
              onChange={(e) => setUserIdea(e.target.value)}
              placeholder="Drop a tone, character, or twist — or leave blank for pure trend synthesis."
              className="bg-card"
            />
          </div>
          <div className="space-y-2">
            <Label>Concepts</Label>
            <Select
              value={numConcepts}
              onValueChange={(v) => setNumConcepts(v ?? "3")}
            >
              <SelectTrigger className="max-w-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {[2, 3, 4, 5, 6].map((n) => (
                  <SelectItem key={n} value={String(n)}>
                    {n} concepts
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </CardContent>
      </Card>

      {loading ? (
        <div className="grid gap-4 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Card key={i}>
              <CardHeader>
                <Skeleton className="h-6 w-3/4" />
                <Skeleton className="h-4 w-full" />
              </CardHeader>
              <CardContent className="space-y-2">
                <Skeleton className="h-2 w-full" />
                <Skeleton className="h-2 w-full" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : concepts.length ? (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            {concepts.map((c) => (
              <Card
                key={c.concept_id}
                className="flex flex-col border-border/80 bg-card/80"
              >
                <CardHeader>
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <CardTitle className="text-lg leading-snug">{c.title}</CardTitle>
                    {result?.selected_concept?.concept_id === c.concept_id ? (
                      <Badge variant="default" className="shrink-0">
                        Committee pick
                      </Badge>
                    ) : null}
                  </div>
                  <CardDescription className="line-clamp-3">
                    {c.logline}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap gap-1">
                    {c.genre.map((g) => (
                      <Badge key={g} variant="secondary">
                        {g}
                      </Badge>
                    ))}
                  </div>
                  <p className="text-sm text-muted-foreground">
                    <span className="font-medium text-foreground">Hook: </span>
                    {c.hook}
                  </p>
                  <div className="space-y-2 pt-2">
                    {Object.entries(
                      c.scores as unknown as Record<string, number>
                    )
                      .filter(([, v]) => typeof v === "number")
                      .map(([k, v]) => (
                        <ScoreBar
                          key={k}
                          label={labelize(k)}
                          value={v}
                          maxValue={10}
                        />
                      ))}
                  </div>
                </CardContent>
                <CardFooter className="mt-auto">
                  <Button
                    type="button"
                    variant="secondary"
                    className="w-full"
                    onClick={() => selectForProject(c)}
                  >
                    Select for Project
                  </Button>
                </CardFooter>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Side-by-side comparison</CardTitle>
              <CardDescription>
                Tab through each concept for the full scoring profile
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Tabs defaultValue={concepts[0]?.concept_id}>
                <TabsList className="mb-4 flex flex-wrap h-auto gap-1">
                  {concepts.map((c) => (
                    <TabsTrigger
                      key={c.concept_id}
                      value={c.concept_id}
                      className="max-w-[200px] truncate text-xs"
                    >
                      {c.title}
                    </TabsTrigger>
                  ))}
                </TabsList>
                {concepts.map((c) => (
                  <TabsContent
                    key={c.concept_id}
                    value={c.concept_id}
                    className="space-y-4"
                  >
                    <p className="text-sm text-muted-foreground whitespace-pre-wrap">
                      {c.story_outline || c.logline}
                    </p>
                    <div className="space-y-2">
                      {Object.entries(
                        c.scores as unknown as Record<string, number>
                      )
                        .filter(([, v]) => typeof v === "number")
                        .map(([k, v]) => (
                          <ScoreBar
                            key={k}
                            label={labelize(k)}
                            value={v}
                            maxValue={10}
                          />
                        ))}
                    </div>
                  </TabsContent>
                ))}
              </Tabs>
            </CardContent>
          </Card>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">
          Generated concepts will appear here. Adjust parameters and generate.
        </p>
      )}
    </div>
  );
}
