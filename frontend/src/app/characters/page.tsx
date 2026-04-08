"use client";

import {
  Anchor,
  ImageIcon,
  Loader2,
  Mic,
  Plus,
  Trash2,
  Upload,
  UserRound,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { EmptyState, LoadingGrid, PageHeader } from "@/components/shared";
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
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { CharacterCard, VoiceAsset } from "@/lib/types";

// ── Pending upload item (before save) ───────────────────────────────────────
interface PendingImage {
  file: File;
  preview: string;
  label: string;
  view: string;
  role: string;
}

// ── Shared image role options ────────────────────────────────────────────────
const IMAGE_ROLES = ["ref", "closeup", "full_body", "expression", "outfit", "ltx_anchor"];

// ── Upload drop zone ─────────────────────────────────────────────────────────
function UploadZone({ onFiles }: { onFiles: (files: FileList) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (e.dataTransfer.files.length) onFiles(e.dataTransfer.files);
      }}
      onClick={() => inputRef.current?.click()}
      className={`flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed p-6 text-center transition-colors ${
        dragging
          ? "border-primary bg-primary/10"
          : "border-border/60 hover:border-primary/50 hover:bg-muted/30"
      }`}
    >
      <Upload className="size-6 text-muted-foreground" />
      <p className="text-sm text-muted-foreground">
        Drop images here or <span className="text-primary">browse</span>
      </p>
      <p className="text-xs text-muted-foreground/60">JPG, PNG, WebP, GIF</p>
      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        multiple
        className="hidden"
        onChange={(e) => e.target.files && onFiles(e.target.files)}
      />
    </div>
  );
}

// ── Character thumbnail ───────────────────────────────────────────────────────
function CharacterThumbnail({ images }: { images: CharacterCard["images"] }) {
  const first = images?.[0];
  if (!first) {
    return (
      <div className="flex h-24 w-full items-center justify-center rounded-md bg-muted/40">
        <UserRound className="size-8 text-muted-foreground/40" />
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={first.path}
      alt=""
      className="h-24 w-full rounded-md object-cover object-top"
      onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }}
    />
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function CharactersPage() {
  const [items, setItems] = useState<CharacterCard[]>([]);
  const [loading, setLoading] = useState(true);

  // create dialog
  const [createOpen, setCreateOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [ageRange, setAgeRange] = useState("");
  const [gender, setGender] = useState("");
  const [hairstyle, setHairstyle] = useState("");
  const [eyeColor, setEyeColor] = useState("");
  const [pendingImages, setPendingImages] = useState<PendingImage[]>([]);

  // detail / edit dialog
  const [detailOpen, setDetailOpen] = useState(false);
  const [active, setActive] = useState<CharacterCard | null>(null);
  const [uploading, setUploading] = useState(false);
  const [deletingImg, setDeletingImg] = useState<number | null>(null);
  const [anchoringImg, setAnchoringImg] = useState<number | null>(null);
  const [deletingChar, setDeletingChar] = useState<string | null>(null);
  const uploadInputRef = useRef<HTMLInputElement>(null);

  // voice picker
  const [allVoices, setAllVoices] = useState<VoiceAsset[]>([]);
  const [linkingVoice, setLinkingVoice] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = (await api.assets.characters.list()) as CharacterCard[];
      setItems(Array.isArray(res) ? res : []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load characters.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // ── Pending image helpers ─────────────────────────────────────────────────
  const addPendingFiles = (files: FileList) => {
    const allowed = ["image/jpeg", "image/png", "image/webp", "image/gif"];
    const next: PendingImage[] = [];
    for (const file of Array.from(files)) {
      if (!allowed.includes(file.type)) {
        toast.error(`${file.name} is not a supported image type.`);
        continue;
      }
      next.push({
        file,
        preview: URL.createObjectURL(file),
        label: "",
        view: "",
        role: "ref",
      });
    }
    setPendingImages((prev) => [...prev, ...next]);
  };

  const removePending = (idx: number) => {
    setPendingImages((prev) => {
      URL.revokeObjectURL(prev[idx].preview);
      return prev.filter((_, i) => i !== idx);
    });
  };

  const updatePending = (idx: number, patch: Partial<PendingImage>) => {
    setPendingImages((prev) => prev.map((p, i) => (i === idx ? { ...p, ...patch } : p)));
  };

  const resetCreateDialog = () => {
    setName("");
    setDescription("");
    setAgeRange("");
    setGender("");
    setHairstyle("");
    setEyeColor("");
    pendingImages.forEach((p) => URL.revokeObjectURL(p.preview));
    setPendingImages([]);
  };

  // ── Create character ──────────────────────────────────────────────────────
  const submitCreate = async () => {
    if (!name.trim()) { toast.error("Name is required."); return; }
    setSaving(true);
    try {
      const card = (await api.assets.characters.create({
        name: name.trim(),
        description: description.trim(),
        age_range: ageRange.trim(),
        gender_presentation: gender.trim(),
        hairstyle: hairstyle.trim(),
        eye_color: eyeColor.trim(),
      })) as CharacterCard;

      for (const pending of pendingImages) {
        const fd = new FormData();
        fd.append("file", pending.file);
        fd.append("label", pending.label);
        fd.append("view", pending.view);
        fd.append("role", pending.role);
        await api.assets.characters.uploadImage(card.character_id, fd);
      }

      toast.success("Character created.");
      setCreateOpen(false);
      resetCreateDialog();
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not create character.");
    } finally {
      setSaving(false);
    }
  };

  // ── Delete character ──────────────────────────────────────────────────────
  const deleteCharacter = async (id: string) => {
    setDeletingChar(id);
    try {
      await api.assets.characters.delete(id);
      setItems((prev) => prev.filter((c) => c.character_id !== id));
      if (active?.character_id === id) { setDetailOpen(false); setActive(null); }
      toast.success("Character deleted.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not delete character.");
    } finally {
      setDeletingChar(null);
    }
  };

  // ── Upload more images (from detail dialog) ───────────────────────────────
  const uploadDetailImage = async (files: FileList) => {
    if (!active) return;
    setUploading(true);
    try {
      let updated: CharacterCard = active;
      for (const file of Array.from(files)) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("role", "ref");
        updated = (await api.assets.characters.uploadImage(active.character_id, fd)) as CharacterCard;
      }
      setActive(updated);
      setItems((prev) => prev.map((c) => (c.character_id === updated.character_id ? updated : c)));
      toast.success(`${files.length} image${files.length > 1 ? "s" : ""} uploaded.`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  };

  // ── Delete image ──────────────────────────────────────────────────────────
  const deleteImage = async (imageIndex: number) => {
    if (!active) return;
    setDeletingImg(imageIndex);
    try {
      const updated = (await api.assets.characters.deleteImage(active.character_id, imageIndex)) as CharacterCard;
      setActive(updated);
      setItems((prev) => prev.map((c) => (c.character_id === updated.character_id ? updated : c)));
      toast.success("Image removed.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not remove image.");
    } finally {
      setDeletingImg(null);
    }
  };

  // ── Set LTX anchor ────────────────────────────────────────────────────────
  const setLtxAnchor = async (imageIndex: number) => {
    if (!active) return;
    setAnchoringImg(imageIndex);
    try {
      const updated = (await api.assets.characters.setLtxAnchor(active.character_id, imageIndex)) as CharacterCard;
      setActive(updated);
      setItems((prev) => prev.map((c) => (c.character_id === updated.character_id ? updated : c)));
      toast.success("LTX 2.3 anchor image set.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not set anchor.");
    } finally {
      setAnchoringImg(null);
    }
  };

  const openDetail = async (card: CharacterCard) => {
    setActive(card);
    setDetailOpen(true);
    try {
      const voices = (await api.assets.voices.list()) as VoiceAsset[];
      setAllVoices(Array.isArray(voices) ? voices : []);
    } catch {
      setAllVoices([]);
    }
  };

  const linkVoice = async (voiceId: string) => {
    if (!active) return;
    setLinkingVoice(true);
    try {
      const payload = { ...active, voice_id: voiceId || "" };
      const updated = (await api.assets.characters.update(active.character_id, payload)) as CharacterCard;
      setActive(updated);
      setItems((prev) => prev.map((c) => (c.character_id === updated.character_id ? updated : c)));
      toast.success(voiceId ? "Voice linked to character." : "Voice link cleared.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not update voice link.");
    } finally {
      setLinkingVoice(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        title="Characters"
        description="Reusable character cards with reference images for continuity and LTX 2.3 generation."
      >
        <Button type="button" className="gap-2" onClick={() => setCreateOpen(true)}>
          <Plus className="size-4" />
          Add Character
        </Button>
      </PageHeader>

      {/* ── Character grid ── */}
      {loading ? (
        <LoadingGrid count={6} columns={3} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<UserRound />}
          title="No characters"
          description="Create a character to attach reference images for consistency and LTX 2.3 generation."
          action={
            <Button type="button" onClick={() => setCreateOpen(true)}>
              <Plus className="mr-2 size-4" /> Add Character
            </Button>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((c) => (
            <Card
              key={c.character_id}
              className="group relative cursor-pointer border-border/80 bg-card/80 transition hover:border-primary/40"
              onClick={() => void openDetail(c)}
            >
              {/* Delete button */}
              <button
                type="button"
                className="absolute right-2 top-2 z-10 hidden rounded-md bg-destructive/90 p-1.5 text-destructive-foreground opacity-0 transition hover:bg-destructive group-hover:flex group-hover:opacity-100"
                onClick={(e) => {
                  e.stopPropagation();
                  void deleteCharacter(c.character_id);
                }}
                disabled={deletingChar === c.character_id}
                title="Delete character"
              >
                {deletingChar === c.character_id ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Trash2 className="size-3.5" />
                )}
              </button>

              <CardHeader className="pb-2">
                <CharacterThumbnail images={c.images} />
              </CardHeader>
              <CardContent className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 space-y-0.5">
                    <CardTitle className="truncate text-base">{c.name}</CardTitle>
                    <CardDescription className="line-clamp-2 text-xs">
                      {c.description || "No description"}
                    </CardDescription>
                  </div>
                  <Badge variant="secondary" className="shrink-0 tabular-nums text-xs">
                    {c.images?.length ?? 0} img
                  </Badge>
                </div>
                <div className="flex flex-wrap gap-1">
                  {c.is_builtin && <Badge variant="secondary" className="text-xs">Built-in</Badge>}
                  {c.images?.some((img) => img.ltx_anchor) && (
                    <Badge variant="outline" className="gap-1 text-xs text-amber-500 border-amber-500/50">
                      <Anchor className="size-2.5" /> LTX anchor
                    </Badge>
                  )}
                  {c.personality_tags?.slice(0, 2).map((tag) => (
                    <Badge key={tag} variant="outline" className="text-xs">{tag}</Badge>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">Click to manage images</p>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* ── Create character dialog ── */}
      <Dialog open={createOpen} onOpenChange={(o) => { if (!o) resetCreateDialog(); setCreateOpen(o); }}>
        <DialogContent className="max-h-[90vh] overflow-y-auto border-border bg-card sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>Add Character</DialogTitle>
          </DialogHeader>

          <div className="grid gap-4 py-2">
            {/* Basic info */}
            <div className="grid gap-2">
              <Label htmlFor="cname">Name <span className="text-destructive">*</span></Label>
              <Input
                id="cname"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Character name"
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="cdesc">Description</Label>
              <Textarea
                id="cdesc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Appearance, personality, outfit notes"
                rows={3}
              />
            </div>

            {/* Optional traits */}
            <div className="grid grid-cols-2 gap-3">
              <div className="grid gap-2">
                <Label htmlFor="cage">Age range</Label>
                <Input id="cage" value={ageRange} onChange={(e) => setAgeRange(e.target.value)} placeholder="e.g. 16-18" />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="cgender">Gender</Label>
                <Input id="cgender" value={gender} onChange={(e) => setGender(e.target.value)} placeholder="e.g. female" />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="chair">Hairstyle</Label>
                <Input id="chair" value={hairstyle} onChange={(e) => setHairstyle(e.target.value)} placeholder="e.g. long silver" />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="ceyes">Eye color</Label>
                <Input id="ceyes" value={eyeColor} onChange={(e) => setEyeColor(e.target.value)} placeholder="e.g. violet" />
              </div>
            </div>

            {/* Reference image upload */}
            <div className="grid gap-2">
              <Label>Reference Images</Label>
              <UploadZone onFiles={addPendingFiles} />
            </div>

            {/* Pending image previews */}
            {pendingImages.length > 0 && (
              <div className="grid gap-3">
                {pendingImages.map((pending, idx) => (
                  <div key={idx} className="flex gap-3 rounded-lg border border-border/60 p-3">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={pending.preview}
                      alt=""
                      className="h-20 w-20 shrink-0 rounded-md object-cover"
                    />
                    <div className="flex min-w-0 flex-1 flex-col gap-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs text-muted-foreground">{pending.file.name}</span>
                        <button
                          type="button"
                          onClick={() => removePending(idx)}
                          className="shrink-0 text-muted-foreground hover:text-destructive"
                        >
                          <X className="size-3.5" />
                        </button>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <Input
                          placeholder="Label (optional)"
                          value={pending.label}
                          onChange={(e) => updatePending(idx, { label: e.target.value })}
                          className="h-7 text-xs"
                        />
                        <select
                          value={pending.role}
                          onChange={(e) => updatePending(idx, { role: e.target.value })}
                          className="h-7 rounded-md border border-input bg-transparent px-2 text-xs focus:outline-none focus:ring-1 focus:ring-ring"
                        >
                          {IMAGE_ROLES.map((r) => (
                            <option key={r} value={r}>{r}</option>
                          ))}
                        </select>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <DialogFooter className="gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => { resetCreateDialog(); setCreateOpen(false); }}
            >
              Cancel
            </Button>
            <Button type="button" disabled={saving} onClick={() => void submitCreate()}>
              {saving ? <Loader2 className="size-4 animate-spin" /> : "Create Character"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* ── Character detail / image management dialog ── */}
      <Dialog open={detailOpen} onOpenChange={setDetailOpen}>
        <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto border-border bg-card">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              {active?.name}
              {active?.is_builtin && <Badge variant="secondary" className="text-xs">Built-in</Badge>}
            </DialogTitle>
          </DialogHeader>

          {active && (
            <div className="space-y-6">
              {/* Character metadata badges */}
              <div className="flex flex-wrap gap-2 text-xs">
                {active.age_range && <Badge variant="outline">{active.age_range}</Badge>}
                {active.gender_presentation && <Badge variant="outline">{active.gender_presentation}</Badge>}
                {active.hairstyle && <Badge variant="outline">{active.hairstyle}</Badge>}
                {active.eye_color && <Badge variant="outline">{active.eye_color} eyes</Badge>}
                {active.default_voice_style && <Badge variant="outline">{active.default_voice_style}</Badge>}
                {active.personality_tags?.map((t) => (
                  <Badge key={t} variant="secondary">{t}</Badge>
                ))}
              </div>

              {active.description && (
                <p className="text-sm text-muted-foreground">{active.description}</p>
              )}

              {/* Voice picker */}
              <div className="rounded-lg border border-border/60 bg-muted/20 p-4 space-y-3">
                <div className="flex items-center gap-1.5 text-sm font-semibold">
                  <Mic className="size-3.5 text-muted-foreground" /> Voice Assignment
                </div>
                <p className="text-xs text-muted-foreground">
                  Link a registered voice asset to this character. The linked voice is used
                  for TTS across all scenes — ensuring a consistent voice even when the
                  character reappears after many shots.
                </p>
                <div className="flex items-center gap-2">
                  <select
                    className="flex-1 h-8 rounded-md border border-input bg-background px-2 text-sm focus:outline-none focus:ring-1 focus:ring-ring disabled:opacity-50"
                    value={active.voice_id ?? ""}
                    disabled={linkingVoice}
                    onChange={(e) => void linkVoice(e.target.value)}
                  >
                    <option value="">— No voice linked —</option>
                    {allVoices.map((v) => (
                      <option key={v.voice_id} value={v.voice_id}>
                        {v.name}
                        {v.character_id === active.character_id ? " (primary)" : ""}
                        {v.approved ? " ✓" : ""}
                      </option>
                    ))}
                  </select>
                  {linkingVoice && <Loader2 className="size-4 animate-spin text-muted-foreground" />}
                </div>
                {active.voice_id && (
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    {(() => {
                      const v = allVoices.find((v) => v.voice_id === active.voice_id);
                      return v ? (
                        <>
                          <Badge variant="secondary" className="text-xs">{v.tts_backend}</Badge>
                          {v.language && <span>{v.language}</span>}
                          {v.approved && <Badge className="text-xs bg-green-500/20 text-green-400 border-green-500/30">approved</Badge>}
                        </>
                      ) : null;
                    })()}
                  </div>
                )}
              </div>

              {/* LTX anchor info box */}
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-amber-400">
                <div className="mb-1 flex items-center gap-1.5 font-semibold">
                  <Anchor className="size-3.5" /> LTX 2.3 Character Attachment
                </div>
                Mark one image as the <strong>LTX anchor</strong> — this reference will be used as the start
                frame (image-to-video) for LTX 2.3 generation, preserving character identity across shots.
                Only one anchor is allowed per character.
              </div>

              {/* Upload more images */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label className="text-sm font-medium">
                    Reference Images ({active.images?.length ?? 0})
                  </Label>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="gap-1.5"
                    disabled={uploading}
                    onClick={() => uploadInputRef.current?.click()}
                  >
                    {uploading ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <ImageIcon className="size-3.5" />
                    )}
                    Upload Images
                  </Button>
                  <input
                    ref={uploadInputRef}
                    type="file"
                    accept="image/*"
                    multiple
                    className="hidden"
                    onChange={(e) => e.target.files && void uploadDetailImage(e.target.files)}
                  />
                </div>

                {active.images?.length ? (
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                    {active.images.map((img, idx) => (
                      <div
                        key={idx}
                        className={`group relative overflow-hidden rounded-lg border transition ${
                          img.ltx_anchor
                            ? "border-amber-500/60 ring-1 ring-amber-500/40"
                            : "border-border/60"
                        }`}
                      >
                        {/* LTX anchor badge */}
                        {img.ltx_anchor && (
                          <div className="absolute left-1.5 top-1.5 z-10 flex items-center gap-1 rounded-md bg-amber-500 px-1.5 py-0.5 text-xs font-semibold text-black">
                            <Anchor className="size-2.5" /> LTX
                          </div>
                        )}

                        {/* Image */}
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={img.path}
                          alt={img.label || `Ref ${idx + 1}`}
                          className="aspect-square w-full object-cover object-top"
                          onError={(e) => {
                            (e.target as HTMLImageElement).src = "";
                            (e.target as HTMLImageElement).classList.add("hidden");
                          }}
                        />

                        {/* Overlay with actions */}
                        <div className="absolute inset-0 flex flex-col justify-end bg-gradient-to-t from-black/70 via-transparent to-transparent opacity-0 transition-opacity group-hover:opacity-100">
                          {img.label || img.role ? (
                            <div className="px-2 pb-1 text-xs text-white/80">
                              {[img.label, img.role].filter(Boolean).join(" · ")}
                            </div>
                          ) : null}
                          <div className="flex gap-1 p-2 pt-0">
                            {!img.ltx_anchor && (
                              <Button
                                type="button"
                                variant="secondary"
                                size="sm"
                                className="h-7 flex-1 gap-1 text-xs"
                                disabled={anchoringImg === idx}
                                onClick={() => void setLtxAnchor(idx)}
                              >
                                {anchoringImg === idx ? (
                                  <Loader2 className="size-3 animate-spin" />
                                ) : (
                                  <Anchor className="size-3" />
                                )}
                                Set LTX
                              </Button>
                            )}
                            <Button
                              type="button"
                              variant="destructive"
                              size="sm"
                              className="h-7 gap-1 text-xs"
                              disabled={deletingImg === idx}
                              onClick={() => void deleteImage(idx)}
                            >
                              {deletingImg === idx ? (
                                <Loader2 className="size-3 animate-spin" />
                              ) : (
                                <Trash2 className="size-3" />
                              )}
                            </Button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed border-border/60 p-8 text-center text-sm text-muted-foreground">
                    No images yet. Upload reference images above.
                  </div>
                )}
              </div>

              {/* Delete character */}
              <div className="border-t border-border/60 pt-4">
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  className="gap-2"
                  disabled={deletingChar === active.character_id}
                  onClick={() => void deleteCharacter(active.character_id)}
                >
                  {deletingChar === active.character_id ? (
                    <Loader2 className="size-4 animate-spin" />
                  ) : (
                    <Trash2 className="size-4" />
                  )}
                  Delete Character
                </Button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
