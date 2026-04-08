"use client";

import { ArrowRight, CheckCircle2, Loader2, Play, Sparkles } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";

export default function SetupPage() {
  const [loading, setLoading] = useState(true);
  const [action, setAction] = useState<string | null>(null);
  const [deps, setDeps] = useState<Record<string, Record<string, unknown>>>({});
  const [codexStatus, setCodexStatus] = useState<Record<string, unknown> | null>(null);
  const [sceneStatus, setSceneStatus] = useState<Record<string, unknown> | null>(null);
  const [wangpPath, setWangpPath] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [depData, codex, scene] = await Promise.all([
        api.setup.dependencies().catch(() => ({})),
        api.setup.codexStatus().catch(() => null),
        api.setup.sceneEngineStatus().catch(() => null),
      ]);
      setDeps(depData as Record<string, Record<string, unknown>>);
      setCodexStatus(codex as Record<string, unknown> | null);
      setSceneStatus(scene as Record<string, unknown> | null);
      setWangpPath(String(((scene as Record<string, unknown> | null)?.generation_engine as Record<string, unknown> | undefined)?.install_path ?? ""));
    } catch {
      toast.error("Failed to check your setup");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const withAction = async (id: string, fn: () => Promise<void>) => {
    setAction(id);
    try {
      await fn();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Action failed");
    } finally {
      setAction(null);
    }
  };

  const ready = Boolean(sceneStatus?.system_ready);
  const checklist = [
    ["Backend OK", true],
    ["Database OK", true],
    ["Wan2GP OK", ["ok", "running", "found_stopped"].includes(String(deps.wangp?.status ?? ""))],
    ["FFmpeg OK", String(deps.ffmpeg?.status ?? "") === "ok"],
    ["Codex OK", Boolean(codexStatus?.authenticated)],
    ["Models detected", String(deps.wan_models?.status ?? "") === "ok" && String(deps.ltx_models?.status ?? "") === "ok"],
    ["System Ready", ready],
  ] as const;

  if (loading) {
    return <div className="flex items-center gap-2 py-24 text-muted-foreground"><Loader2 className="size-6 animate-spin" />Checking your system...</div>;
  }

  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <PageHeader title="Welcome to VideoForge" description="Set up the Wan2GP single-scene engine, validate the local runtime, and start creating long-form video scenes." />

      <Card>
        <CardHeader><CardTitle>Readiness Checklist</CardTitle><CardDescription>The app only needs a small set of services to be ready.</CardDescription></CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {checklist.map(([label, ok]) => <div key={label} className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">{ok ? <CheckCircle2 className="size-4 text-green-500" /> : <div className="size-4 rounded-full border border-muted-foreground/40" />}{label}</div>)}
        </CardContent>
      </Card>

      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-1">
          <CardHeader><CardTitle>1. Codex</CardTitle><CardDescription>Scene planning, writing, refinement, review, and retries run through Codex.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <div className="text-sm text-muted-foreground">{codexStatus?.authenticated ? "Authenticated with ChatGPT." : codexStatus?.package_installed === false ? "codex-auth is not installed yet." : "Sign in to enable the scene engine."}</div>
            <Button onClick={() => void withAction("codex", async () => { const result = await api.setup.codexAuth() as { status: string }; if (result.status !== "authenticated") throw new Error(`Auth result: ${result.status}`); await api.setup.llmReinit(); await load(); })} disabled={action !== null}>{action === "codex" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Sparkles className="mr-2 size-4" />}{codexStatus?.authenticated ? "Re-authenticate" : "Sign in with ChatGPT"}</Button>
          </CardContent>
        </Card>

        <Card className="xl:col-span-1">
          <CardHeader><CardTitle>2. Wan2GP</CardTitle><CardDescription>Point VideoForge at your Wan2GP install, then validate the headless launcher.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>Wan2GP folder</Label>
              <div className="flex gap-2">
                <Input value={wangpPath} placeholder="C:\\Users\\Usuario\\Documents\\AI\\Wan2GP" onChange={(e) => setWangpPath(e.target.value)} />
                <Button variant="outline" onClick={() => void withAction("detect", async () => { const result = await api.setup.wangpDetect() as Record<string, unknown>; const path = String(result.install_path ?? ""); if (path) setWangpPath(path); await load(); })} disabled={action !== null}>Detect</Button>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void withAction("save", async () => { await api.setup.wangpSetPath(wangpPath); await load(); })} disabled={!wangpPath || action !== null}>Save Path</Button>
              <Button variant="outline" onClick={() => void withAction("boot", async () => { await api.setup.wangpBoot(); await load(); })} disabled={action !== null}>{action === "boot" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Play className="mr-2 size-4" />}Boot Headless</Button>
            </div>
            <div className="text-sm text-muted-foreground">
              Still model: {String(((sceneStatus?.image_model as Record<string, unknown> | undefined)?.configured) ?? "z_image_control2_1")}
              <br />
              Video model: {String(((sceneStatus?.video_model as Record<string, unknown> | undefined)?.configured) ?? "ltx2_22B_distilled_gguf_q8_0")}
            </div>
          </CardContent>
        </Card>

        <Card className="xl:col-span-1">
          <CardHeader><CardTitle>3. FFmpeg and Assets</CardTitle><CardDescription>FFmpeg powers muxing and verification, and the built-in cast gives the scene engine a ready starting point.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <Badge variant={String(deps.ffmpeg?.status ?? "") === "ok" ? "secondary" : "destructive"}>{String(deps.ffmpeg?.detail ?? "FFmpeg status unavailable")}</Badge>
            <Button onClick={() => void withAction("bootstrap", async () => { await api.setup.bootstrapSceneEngine(false); await load(); })} disabled={action !== null}>{action === "bootstrap" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Sparkles className="mr-2 size-4" />}Bootstrap Built-ins</Button>
            <div className="text-sm text-muted-foreground">Built-in characters ready: {String(sceneStatus?.built_in_characters ?? 0)}</div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle>Next Step</CardTitle><CardDescription>Once the checklist is green, the app is ready to plan and render a story-driven scene with Wan2GP.</CardDescription></CardHeader>
        <CardContent className="flex flex-wrap gap-3">
          <Link href="/create-scene"><Button disabled={!ready}>Create a Scene <ArrowRight className="ml-2 size-4" /></Button></Link>
          <Link href="/settings"><Button variant="outline">Open Settings</Button></Link>
        </CardContent>
      </Card>
    </div>
  );
}
