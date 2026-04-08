"use client";

import { Loader2, Play, PowerOff, RefreshCw, RotateCcw, Sparkles, Wrench } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { PageHeader, StatusBadge } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";

type ModelEntry = { model_type: string; label?: string; installed?: boolean; missing_requirements?: string[] };

function statusDot(status: string) {
  const cls = status === "ok" || status === "running" ? "bg-green-500" : status === "found_stopped" ? "bg-amber-500" : "bg-red-500";
  return <span className={`inline-block size-2.5 rounded-full ${cls}`} />;
}

export default function SettingsPage() {
  const [loading, setLoading] = useState(true);
  const [deps, setDeps] = useState<Record<string, Record<string, unknown>>>({});
  const [codexStatus, setCodexStatus] = useState<Record<string, unknown> | null>(null);
  const [sceneStatus, setSceneStatus] = useState<Record<string, unknown> | null>(null);
  const [writable, setWritable] = useState<Record<string, unknown>>({});
  const [installPath, setInstallPath] = useState("");
  const [selectedImage, setSelectedImage] = useState("");
  const [selectedVideo, setSelectedVideo] = useState("");
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [action, setAction] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [depData, codex, scene, writableSettings] = await Promise.all([
        api.setup.dependencies().catch(() => ({})),
        api.setup.codexStatus().catch(() => null),
        api.setup.sceneEngineStatus().catch(() => null),
        api.setup.getWritableSettings().catch(() => ({})),
      ]);
      setDeps(depData as Record<string, Record<string, unknown>>);
      setCodexStatus(codex as Record<string, unknown> | null);
      setSceneStatus(scene as Record<string, unknown> | null);
      setWritable(writableSettings as Record<string, unknown>);
      setInstallPath(String((writableSettings as Record<string, unknown>).wangp_install_path ?? ""));
      setSelectedImage(String((writableSettings as Record<string, unknown>).wangp_image_model_type ?? "z_image_control2_1"));
      setSelectedVideo(String((writableSettings as Record<string, unknown>).wangp_video_model_type ?? "ltx2_22B_distilled_gguf_q8_0"));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }, []);

  const checkBackend = useCallback(async () => {
    try {
      const res = await fetch("/api/start-backend");
      const data = await res.json() as { running: boolean };
      setBackendOnline(Boolean(data.running));
    } catch {
      setBackendOnline(false);
    }
  }, []);

  useEffect(() => {
    void load();
    void checkBackend();
  }, [checkBackend, load]);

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

  const imageModels = (((sceneStatus?.wangp_models as Record<string, unknown> | undefined)?.image_models) as ModelEntry[] | undefined) ?? [];
  const videoModels = (((sceneStatus?.wangp_models as Record<string, unknown> | undefined)?.video_models) as ModelEntry[] | undefined) ?? [];
  const chosenImage = imageModels.find((model) => model.model_type === selectedImage);
  const chosenVideo = videoModels.find((model) => model.model_type === selectedVideo);
  const readiness = [
    ["Backend OK", backendOnline === true],
    ["Database OK", String((deps.database?.status ?? "ok")) !== "error"],
    ["Wan2GP OK", ["ok", "running", "found_stopped"].includes(String(deps.wangp?.status ?? ""))],
    ["FFmpeg OK", String(deps.ffmpeg?.status ?? "") === "ok"],
    ["Codex OK", ["ok", "running"].includes(String(deps.codex_auth?.status ?? ""))],
    ["Models detected", String(deps.wan_models?.status ?? "") === "ok" && String(deps.ltx_models?.status ?? "") === "ok"],
    ["System Ready", Boolean(sceneStatus?.system_ready)],
  ] as const;

  const modelWarning = useMemo(() => {
    if (chosenImage && chosenImage.installed === false) return `${chosenImage.label ?? chosenImage.model_type} is not downloaded yet. Download it in Wan2GP before using it in Create Scene.`;
    if (chosenVideo && chosenVideo.installed === false) return `${chosenVideo.label ?? chosenVideo.model_type} is not downloaded yet. Download it in Wan2GP before using it in Create Scene.`;
    return null;
  }, [chosenImage, chosenVideo]);

  if (loading) {
    return <div className="flex items-center gap-2 py-24 text-muted-foreground"><Loader2 className="size-6 animate-spin" />Loading settings...</div>;
  }

  return (
    <div className="space-y-8">
      <PageHeader title="Settings" description="Configure the Wan2GP single-scene engine, Codex reasoning, and the local runtime VideoForge uses." />

      <Card>
        <CardHeader><CardTitle>System Ready</CardTitle><CardDescription>Clean readiness checklist for the Wan2GP scene engine.</CardDescription></CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {readiness.map(([label, ok]) => <div key={label} className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">{statusDot(ok ? "ok" : "missing")}<span>{label}</span></div>)}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Backend Control</CardTitle><CardDescription>Start, restart, or stop the API process without leaving the app.</CardDescription></CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          <Badge variant={backendOnline ? "secondary" : "outline"}>{backendOnline ? "Online" : "Offline"}</Badge>
          <Button size="sm" onClick={() => void withAction("start", async () => { await fetch("/api/start-backend", { method: "POST" }); await checkBackend(); })} disabled={action !== null || backendOnline === true}>{action === "start" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Play className="mr-2 size-4" />}Start</Button>
          <Button size="sm" variant="outline" onClick={() => void withAction("restart", async () => { await fetch("/api/restart-backend", { method: "POST" }); await checkBackend(); })} disabled={action !== null}>{action === "restart" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <RotateCcw className="mr-2 size-4" />}Restart</Button>
          <Button size="sm" variant="destructive" onClick={() => void withAction("stop", async () => { await fetch("/api/shutdown-backend", { method: "POST" }); await checkBackend(); })} disabled={action !== null || backendOnline === false}>{action === "stop" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <PowerOff className="mr-2 size-4" />}Shutdown</Button>
          <Button size="sm" variant="ghost" onClick={() => { void load(); void checkBackend(); }}><RefreshCw className="mr-2 size-4" />Refresh</Button>
        </CardContent>
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Codex Reasoning</CardTitle><CardDescription>Planning, writing, prompt refinement, review reasoning, and retry diagnosis all run through Codex.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between"><span className="text-sm">Authentication</span><StatusBadge status={String(codexStatus?.authenticated ? "ok" : "missing")} /></div>
            <div className="text-sm text-muted-foreground">{codexStatus?.authenticated ? "Authenticated with your ChatGPT subscription." : codexStatus?.package_installed === false ? "codex-auth is not installed yet." : "Sign in to enable scene planning and review."}</div>
            <Button onClick={() => void withAction("codex", async () => { const result = await api.setup.codexAuth() as { status: string }; if (result.status !== "authenticated") throw new Error(`Auth result: ${result.status}`); await api.setup.llmReinit(); await load(); })} disabled={action !== null}>{action === "codex" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Sparkles className="mr-2 size-4" />}{codexStatus?.authenticated ? "Re-authenticate" : "Sign in with ChatGPT"}</Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Wan2GP Runtime</CardTitle><CardDescription>Point VideoForge to your Wan2GP folder, boot it headless, and choose the still and video models used by the scene engine.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>Wan2GP install path</Label>
              <div className="flex gap-2">
                <Input value={installPath} placeholder="C:\\Users\\Usuario\\Documents\\AI\\Wan2GP" onChange={(e) => setInstallPath(e.target.value)} />
                <Button variant="outline" onClick={() => void withAction("detect", async () => { const result = await api.setup.wangpDetect() as Record<string, unknown>; const path = String(result.install_path ?? ""); if (path) setInstallPath(path); await load(); })} disabled={action !== null}>Detect</Button>
                <Button onClick={() => void withAction("save-path", async () => { await api.setup.wangpSetPath(installPath); await load(); })} disabled={!installPath || action !== null}>Save</Button>
              </div>
            </div>
            <div className="flex flex-wrap gap-3">
              <Button variant="outline" onClick={() => void withAction("boot", async () => { await api.setup.wangpBoot(); await load(); })} disabled={action !== null}>{action === "boot" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Play className="mr-2 size-4" />}Boot Headless</Button>
              <Button variant="outline" onClick={() => void withAction("stop-wangp", async () => { await api.setup.wangpStop(); await load(); })} disabled={action !== null}>{action === "stop-wangp" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <PowerOff className="mr-2 size-4" />}Stop</Button>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="space-y-2">
                <Label>Still model</Label>
                <Select value={selectedImage} onValueChange={(value) => value && setSelectedImage(value)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{imageModels.map((model) => <SelectItem key={model.model_type} value={model.model_type}>{model.label ?? model.model_type}{model.installed ? " (Installed)" : " (Missing)"}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label>Video model</Label>
                <Select value={selectedVideo} onValueChange={(value) => value && setSelectedVideo(value)}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{videoModels.map((model) => <SelectItem key={model.model_type} value={model.model_type}>{model.label ?? model.model_type}{model.installed ? " (Installed)" : " (Missing)"}</SelectItem>)}</SelectContent>
                </Select>
              </div>
            </div>
            {modelWarning ? <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">{modelWarning}</div> : null}
            <Button onClick={() => void withAction("select-models", async () => { await api.setup.wangpSelectModels({ image_model_type: selectedImage, video_model_type: selectedVideo }); await load(); })} disabled={action !== null || !selectedImage || !selectedVideo}>{action === "select-models" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Wrench className="mr-2 size-4" />}Save Model Selection</Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle>General Runtime</CardTitle><CardDescription>Small app-level settings that affect the local experience without changing the scene engine architecture.</CardDescription></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-3">
          <div className="space-y-2">
            <Label>Performance profile</Label>
            <Select value={String(writable.performance_profile ?? "balanced")} onValueChange={(value) => void withAction("performance", async () => { await api.setup.updateSettings({ performance_profile: value }); await load(); })}>
              <SelectTrigger><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="balanced">Balanced</SelectItem>
                <SelectItem value="low_vram">Low VRAM</SelectItem>
                <SelectItem value="quality">Quality</SelectItem>
                <SelectItem value="overnight_max_quality">Overnight Max Quality</SelectItem>
                <SelectItem value="remote_assisted">Remote Assisted</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-center justify-between rounded-lg border px-4 py-3">
            <div><div className="text-sm font-medium">Headless boot</div><div className="text-xs text-muted-foreground">Validate Wan2GP at backend startup.</div></div>
            <Switch checked={Boolean(writable.wangp_headless_boot ?? true)} onCheckedChange={(checked) => void withAction("headless", async () => { await api.setup.updateSettings({ wangp_headless_boot: checked }); await load(); })} />
          </div>
          <div className="flex items-center justify-between rounded-lg border px-4 py-3">
            <div><div className="text-sm font-medium">Debug logging</div><div className="text-xs text-muted-foreground">Per-request logs stay off unless you enable debug mode.</div></div>
            <Switch checked={Boolean(writable.debug ?? false)} onCheckedChange={(checked) => void withAction("debug", async () => { await api.setup.updateSettings({ debug: checked }); await load(); })} />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Scene Assets</CardTitle><CardDescription>Provision the built-in cast used by the single-scene engine.</CardDescription></CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          <Badge variant="secondary">{String(sceneStatus?.built_in_characters ?? 0)} built-in characters</Badge>
          <Button onClick={() => void withAction("bootstrap", async () => { await api.setup.bootstrapSceneEngine(false); await load(); })} disabled={action !== null}>{action === "bootstrap" ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Sparkles className="mr-2 size-4" />}Bootstrap Built-ins</Button>
        </CardContent>
      </Card>
    </div>
  );
}
