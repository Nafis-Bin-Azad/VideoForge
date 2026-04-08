"use client";

import { Loader2, Mic, Plus, Trash2, Link as LinkIcon } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { CharacterCard, VoiceAsset } from "@/lib/types";

type CreateForm = {
  name: string;
  character_id: string;
  source_wav: string;
  notes: string;
  quality_score: string;
};

const EMPTY_FORM: CreateForm = { name: "", character_id: "", source_wav: "", notes: "", quality_score: "0" };

export default function VoicesPage() {
  const [voices, setVoices] = useState<VoiceAsset[]>([]);
  const [characters, setCharacters] = useState<CharacterCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<CreateForm>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [linkVoiceId, setLinkVoiceId] = useState<string | null>(null);
  const [linkCharId, setLinkCharId] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [voiceData, charData] = await Promise.all([
        api.assets.voices.list() as Promise<VoiceAsset[]>,
        api.assets.characters.list() as Promise<CharacterCard[]>,
      ]);
      setVoices(voiceData);
      setCharacters(charData);
    } catch {
      toast.error("Failed to load voices");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const charById = (id: string) => characters.find((c) => c.character_id === id);

  const handleCreate = async () => {
    if (!form.name.trim()) return toast.error("Name is required");
    setSaving(true);
    try {
      await api.assets.voices.create({
        name: form.name.trim(),
        character_id: form.character_id,
        source_wav: form.source_wav,
        notes: form.notes,
        quality_score: parseFloat(form.quality_score) || 0,
      });
      toast.success("Voice created");
      setForm(EMPTY_FORM);
      setCreating(false);
      await load();
    } catch {
      toast.error("Failed to create voice");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string, name: string) => {
    if (!confirm(`Delete voice "${name}"? This cannot be undone.`)) return;
    try {
      await api.assets.voices.delete(id);
      toast.success("Deleted");
      await load();
    } catch {
      toast.error("Failed to delete");
    }
  };

  const handleLink = async () => {
    if (!linkVoiceId || !linkCharId.trim()) return toast.error("Select a character first");
    setSaving(true);
    try {
      await api.assets.voices.linkCharacter(linkVoiceId, linkCharId.trim());
      toast.success("Voice linked to character");
      setLinkVoiceId(null);
      setLinkCharId("");
      await load();
    } catch {
      toast.error("Failed to link");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        title="Voice Assets"
        description="Manage voice identities for @voice(id) tokens. Link voices to characters for speaker continuity."
      >
        <Button onClick={() => setCreating((v) => !v)}>
          <Plus className="mr-2 size-4" />
          {creating ? "Cancel" : "New Voice"}
        </Button>
      </PageHeader>

      {creating ? (
        <Card>
          <CardHeader><CardTitle>Create Voice</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2">
                <Label>Name *</Label>
                <Input
                  placeholder="sakura_voice or Sakura – Scene 1"
                  value={form.name}
                  onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label>Link to character</Label>
                <select
                  className="flex h-9 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-xs focus:outline-none focus:ring-1 focus:ring-ring"
                  value={form.character_id}
                  onChange={(e) => setForm((f) => ({ ...f, character_id: e.target.value }))}
                >
                  <option value="">— none —</option>
                  {characters.map((c) => (
                    <option key={c.character_id} value={c.character_id}>{c.name}</option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                <Label>Source WAV path</Label>
                <Input
                  placeholder="/path/to/voice_sample.wav"
                  value={form.source_wav}
                  onChange={(e) => setForm((f) => ({ ...f, source_wav: e.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label>Quality score (0–10)</Label>
                <Input
                  type="number" min="0" max="10" step="0.1"
                  value={form.quality_score}
                  onChange={(e) => setForm((f) => ({ ...f, quality_score: e.target.value }))}
                />
              </div>
              <div className="space-y-2 md:col-span-2">
                <Label>Notes</Label>
                <Textarea
                  placeholder="High clarity, soft tone, slight reverb applied."
                  className="min-h-16"
                  value={form.notes}
                  onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))}
                />
              </div>
            </div>
            <Button onClick={handleCreate} disabled={saving}>
              {saving ? <Loader2 className="mr-2 size-4 animate-spin" /> : <Plus className="mr-2 size-4" />}
              Create
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {/* Link panel */}
      {linkVoiceId ? (
        <Card>
          <CardHeader>
            <CardTitle>Link Voice to Character</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3 items-end">
            <div className="space-y-2 flex-1 min-w-48">
              <Label>Character</Label>
              <select
                className="flex h-9 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-xs focus:outline-none focus:ring-1 focus:ring-ring"
                value={linkCharId}
                onChange={(e) => setLinkCharId(e.target.value)}
              >
                <option value="">— select —</option>
                {characters.map((c) => (
                  <option key={c.character_id} value={c.character_id}>{c.name}</option>
                ))}
              </select>
            </div>
            <Button onClick={handleLink} disabled={saving} size="sm">
              {saving ? <Loader2 className="mr-2 size-4 animate-spin" /> : <LinkIcon className="mr-2 size-4" />}
              Link
            </Button>
            <Button variant="outline" size="sm" onClick={() => { setLinkVoiceId(null); setLinkCharId(""); }}>
              Cancel
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {loading ? (
        <div className="flex items-center gap-2 text-muted-foreground py-8">
          <Loader2 className="size-5 animate-spin" /> Loading voices…
        </div>
      ) : null}

      {!loading && voices.length === 0 ? (
        <div className="flex flex-col items-center gap-3 py-16 text-muted-foreground">
          <Mic className="size-10" />
          <p>No voices yet. Create one to use @voice(id) tokens for speaker continuity.</p>
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {voices.map((v) => {
          const linkedChar = v.character_id ? charById(v.character_id) : null;
          return (
            <Card key={v.voice_id} className="flex flex-col">
              <CardHeader className="pb-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">{v.name}</CardTitle>
                    <p className="mt-1 font-mono text-xs text-muted-foreground">@voice({v.voice_id.slice(0, 8)}…)</p>
                  </div>
                  <div className="flex gap-1">
                    <Button
                      variant="ghost" size="icon"
                      onClick={() => setLinkVoiceId(v.voice_id)}
                      title="Link to character"
                    >
                      <LinkIcon className="size-4" />
                    </Button>
                    <Button
                      variant="ghost" size="icon"
                      onClick={() => void handleDelete(v.voice_id, v.name)}
                    >
                      <Trash2 className="size-4 text-destructive" />
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-2 flex-1 text-sm">
                {linkedChar ? (
                  <div className="flex items-center gap-1">
                    <Badge variant="secondary">{linkedChar.name}</Badge>
                  </div>
                ) : (
                  <p className="text-xs text-amber-400">Not linked to a character</p>
                )}
                {v.source_wav ? (
                  <p className="truncate font-mono text-xs text-muted-foreground" title={v.source_wav}>
                    {v.source_wav}
                  </p>
                ) : (
                  <p className="text-xs text-muted-foreground">No source WAV — will use text-only TTS</p>
                )}
                {v.quality_score > 0 ? (
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-muted-foreground">Quality</span>
                    <Badge variant="outline" className="text-xs">{v.quality_score.toFixed(1)}</Badge>
                  </div>
                ) : null}
                {v.notes ? <p className="text-xs italic text-muted-foreground line-clamp-2">{v.notes}</p> : null}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
