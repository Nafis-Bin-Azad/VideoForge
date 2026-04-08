"use client";

import { Plus, Trash2 } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/shared";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { synthesizePreviewWavUrl } from "@/lib/wav-preview";
import { cn } from "@/lib/utils";

type VoicePreset = {
  id: string;
  name: string;
  voice_id: string;
  language: string;
  speed: number;
};

const VOICE_OPTIONS = [
  "default",
  "male",
  "female",
  "narrator",
  "japanese_female",
  "japanese_male",
  "young_female",
  "deep_male",
] as const;

const DEMO_SUBTITLES = [
  { t: "0:00", text: "[Opening — ambient pad]" },
  { t: "0:02", text: "In a neon-lit ward, the pact is sealed." },
  { t: "0:06", text: "She whispers the title — and the city listens." },
  { t: "0:10", text: "[ED cue — strings swell]" },
];

export function AudioStudioTabs() {
  const [ttsText, setTtsText] = useState(
    "Welcome to Audio Studio. This is a local waveform preview."
  );
  const [voice, setVoice] = useState<string>(VOICE_OPTIONS[0]);
  const [speed, setSpeed] = useState(1);
  const [pitch, setPitch] = useState(1);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  const [presets, setPresets] = useState<VoicePreset[]>([
    {
      id: "p1",
      name: "Trailer JP",
      voice_id: "japanese_female",
      language: "ja",
      speed: 1.05,
    },
    {
      id: "p2",
      name: "Narration EN",
      voice_id: "narrator",
      language: "en",
      speed: 0.95,
    },
  ]);
  const [newPreset, setNewPreset] = useState({
    name: "",
    voice_id: "default",
    language: "en",
    speed: 1,
  });

  const [videoPath, setVideoPath] = useState("");
  const [audioPath, setAudioPath] = useState("");
  const [subtitlePath, setSubtitlePath] = useState("");
  const [muxFormat, setMuxFormat] = useState<"mkv" | "mp4">("mkv");

  const revokeOld = useCallback(() => {
    if (audioUrl) URL.revokeObjectURL(audioUrl);
  }, [audioUrl]);

  const handleGenerateTts = async () => {
    setGenerating(true);
    try {
      revokeOld();
      await new Promise((r) => setTimeout(r, 280));
      const base = voice.includes("japanese") ? 440 : 220;
      const url = synthesizePreviewWavUrl(base, speed, pitch, 1.2);
      setAudioUrl(url);
      toast.success("Preview waveform ready (local demo — wire TTS API for production).");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "TTS preview failed");
    } finally {
      setGenerating(false);
    }
  };

  const addPreset = () => {
    if (!newPreset.name.trim()) {
      toast.error("Preset name is required");
      return;
    }
    setPresets((p) => [
      ...p,
      {
        id: crypto.randomUUID(),
        name: newPreset.name.trim(),
        voice_id: newPreset.voice_id,
        language: newPreset.language,
        speed: newPreset.speed,
      },
    ]);
    setNewPreset({ name: "", voice_id: "default", language: "en", speed: 1 });
    toast.success("Preset added");
  };

  const removePreset = (id: string) => {
    setPresets((p) => p.filter((x) => x.id !== id));
  };

  const muxHint = useMemo(
    () =>
      "Muxing runs on the render worker. Confirm paths exist on the host machine.",
    []
  );

  return (
    <Tabs defaultValue="tts" className="space-y-6">
      <TabsList className="grid w-full max-w-xl grid-cols-4">
        <TabsTrigger value="tts">TTS Test</TabsTrigger>
        <TabsTrigger value="presets">Voice Presets</TabsTrigger>
        <TabsTrigger value="subs">Subtitles</TabsTrigger>
        <TabsTrigger value="mux">Muxing</TabsTrigger>
      </TabsList>

      <TabsContent value="tts" className="space-y-4">
        <Card className="border-border/80 bg-card/50">
          <CardHeader>
            <CardTitle>TTS Test</CardTitle>
            <CardDescription>
              Preview a local waveform; replace with your inference endpoint when available.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="tts-text">Text</Label>
              <Textarea
                id="tts-text"
                value={ttsText}
                onChange={(e) => setTtsText(e.target.value)}
                rows={5}
                className="resize-y font-mono text-sm"
              />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label>Voice</Label>
                <Select value={voice} onValueChange={(v) => { if (v) setVoice(v); }}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {VOICE_OPTIONS.map((v) => (
                      <SelectItem key={v} value={v}>
                        {v.replace(/_/g, " ")}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-2">
                  <Label htmlFor="spd">Speed</Label>
                  <Input
                    id="spd"
                    type="number"
                    step={0.05}
                    min={0.25}
                    max={3}
                    value={speed}
                    onChange={(e) => setSpeed(Number(e.target.value))}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="pch">Pitch</Label>
                  <Input
                    id="pch"
                    type="number"
                    step={0.05}
                    min={0.5}
                    max={2}
                    value={pitch}
                    onChange={(e) => setPitch(Number(e.target.value))}
                  />
                </div>
              </div>
            </div>
            <Button onClick={handleGenerateTts} disabled={generating}>
              {generating ? "Generating…" : "Generate"}
            </Button>
            <Separator />
            {audioUrl ? (
              <div className="space-y-2">
                <Label>Result</Label>
                <audio controls className="w-full max-w-md" src={audioUrl} />
              </div>
            ) : (
              <EmptyState
                icon={<span className="text-4xl">🎧</span>}
                title="No audio yet"
                description="Generate a preview to hear the waveform."
              />
            )}
          </CardContent>
        </Card>
      </TabsContent>

      <TabsContent value="presets" className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          {presets.map((p) => (
            <Card key={p.id} className="border-border/80 bg-card/50">
              <CardHeader className="flex flex-row items-start justify-between gap-2 space-y-0">
                <div>
                  <CardTitle className="text-base">{p.name}</CardTitle>
                  <CardDescription className="font-mono text-xs">
                    {p.voice_id} · {p.language} · {p.speed}x
                  </CardDescription>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => removePreset(p.id)}
                  aria-label="Remove preset"
                >
                  <Trash2 className="size-4" />
                </Button>
              </CardHeader>
            </Card>
          ))}
        </div>
        <Card className="border-dashed border-primary/30 bg-muted/20">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Plus className="size-4" />
              Add Preset
            </CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-2">
              <Label>Name</Label>
              <Input
                value={newPreset.name}
                onChange={(e) => setNewPreset((s) => ({ ...s, name: e.target.value }))}
                placeholder="My narrator"
              />
            </div>
            <div className="space-y-2">
              <Label>voice_id</Label>
              <Input
                value={newPreset.voice_id}
                onChange={(e) => setNewPreset((s) => ({ ...s, voice_id: e.target.value }))}
              />
            </div>
            <div className="space-y-2">
              <Label>Language</Label>
              <Input
                value={newPreset.language}
                onChange={(e) => setNewPreset((s) => ({ ...s, language: e.target.value }))}
              />
            </div>
            <div className="space-y-2">
              <Label>Speed</Label>
              <Input
                type="number"
                step={0.05}
                value={newPreset.speed}
                onChange={(e) =>
                  setNewPreset((s) => ({ ...s, speed: Number(e.target.value) }))
                }
              />
            </div>
            <div className="sm:col-span-2 lg:col-span-4">
              <Button type="button" onClick={addPreset}>
                Add Preset
              </Button>
            </div>
          </CardContent>
        </Card>
      </TabsContent>

      <TabsContent value="subs">
        <Card className="border-border/80 bg-card/50">
          <CardHeader>
            <CardTitle>Subtitle timeline</CardTitle>
            <CardDescription>
              Preview how cues align on the editing timeline (sample data).
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="relative rounded-lg border border-border/80 bg-muted/20 p-4">
              <div className="absolute left-0 top-0 h-full w-px bg-primary/40" />
              <ul className="space-y-3 pl-6">
                {DEMO_SUBTITLES.map((line, i) => (
                  <li
                    key={i}
                    className={cn(
                      "relative rounded-md border border-border/60 bg-background/60 px-3 py-2 text-sm",
                      "before:absolute before:-left-4 before:top-3 before:size-2 before:rounded-full before:bg-primary"
                    )}
                  >
                    <span className="font-mono text-xs text-muted-foreground">{line.t}</span>
                    <p className="mt-1">{line.text}</p>
                  </li>
                ))}
              </ul>
            </div>
          </CardContent>
        </Card>
      </TabsContent>

      <TabsContent value="mux">
        <Card className="border-border/80 bg-card/50">
          <CardHeader>
            <CardTitle>Mux video + audio + subtitles</CardTitle>
            <CardDescription>{muxHint}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="vpath">video_path</Label>
                <Input
                  id="vpath"
                  value={videoPath}
                  onChange={(e) => setVideoPath(e.target.value)}
                  placeholder="C:\output\scene_01.mkv"
                  className="font-mono text-xs"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="apath">audio_path</Label>
                <Input
                  id="apath"
                  value={audioPath}
                  onChange={(e) => setAudioPath(e.target.value)}
                  placeholder="C:\output\scene_01.wav"
                  className="font-mono text-xs"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="spath">subtitle_path</Label>
                <Input
                  id="spath"
                  value={subtitlePath}
                  onChange={(e) => setSubtitlePath(e.target.value)}
                  placeholder="C:\output\scene_01.srt"
                  className="font-mono text-xs"
                />
              </div>
              <div className="space-y-2">
                <Label>output_format</Label>
                <Select
                  value={muxFormat}
                  onValueChange={(v) => setMuxFormat(v as "mkv" | "mp4")}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="mkv">mkv</SelectItem>
                    <SelectItem value="mp4">mp4</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <Button
              type="button"
              onClick={() => {
                if (!videoPath.trim() || !audioPath.trim()) {
                  toast.error("Video and audio paths are required");
                  return;
                }
                toast.message("Mux queued", {
                  description: `Target: ${muxFormat.toUpperCase()} (worker integration required).`,
                });
              }}
            >
              Mux
            </Button>
          </CardContent>
        </Card>
      </TabsContent>
    </Tabs>
  );
}
