"use client";

import { Loader2, Palette, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
  EmptyState,
  ImageGallery,
  LoadingGrid,
  PageHeader,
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
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { StylePack } from "@/lib/types";

export default function StylePacksPage() {
  const [items, setItems] = useState<StylePack[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [descriptorsRaw, setDescriptorsRaw] = useState("");
  const [promptPrefix, setPromptPrefix] = useState("");
  const [detailOpen, setDetailOpen] = useState(false);
  const [active, setActive] = useState<StylePack | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = (await api.assets.styles.list()) as StylePack[];
      setItems(Array.isArray(res) ? res : []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load style packs.");
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const submit = async () => {
    if (!name.trim()) {
      toast.error("Name is required.");
      return;
    }
    const style_descriptors = descriptorsRaw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    setSaving(true);
    try {
      await api.assets.styles.create({
        name: name.trim(),
        description: description.trim(),
        style_descriptors,
        prompt_prefix: promptPrefix.trim(),
      });
      toast.success("Style pack created.");
      setDialogOpen(false);
      setName("");
      setDescription("");
      setDescriptorsRaw("");
      setPromptPrefix("");
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not create style pack.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        title="Style Packs"
        description="Curated visual language: descriptors, prompts, and reference stills."
      >
        <Button
          type="button"
          className="gap-2"
          onClick={() => setDialogOpen(true)}
        >
          <Plus className="size-4" />
          Create Style Pack
        </Button>
      </PageHeader>

      {loading ? (
        <LoadingGrid count={6} columns={3} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<Palette />}
          title="No style packs"
          description="Define a style pack to bias generation toward a consistent look."
          action={
            <Button type="button" onClick={() => setDialogOpen(true)}>
              <Plus className="mr-2 size-4" />
              Create Style Pack
            </Button>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((p) => (
            <Card
              key={p.pack_id || p.name}
              className="cursor-pointer border-border/80 bg-card/80 transition hover:border-primary/40"
              onClick={() => {
                setActive(p);
                setDetailOpen(true);
              }}
            >
              <CardHeader>
                <CardTitle className="text-lg">{p.name}</CardTitle>
                <CardDescription className="line-clamp-3">
                  {p.description || "—"}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap gap-1.5">
                  {(p.style_descriptors ?? []).slice(0, 8).map((d) => (
                    <Badge key={d} variant="outline" className="text-xs font-normal">
                      {d}
                    </Badge>
                  ))}
                </div>
                <Badge variant="secondary" className="tabular-nums">
                  {p.images?.length ?? 0} images
                </Badge>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="border-border bg-card sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Create style pack</DialogTitle>
          </DialogHeader>
          <div className="grid gap-4 py-2">
            <div className="grid gap-2">
              <Label htmlFor="spname">Name</Label>
              <Input
                id="spname"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Neon cyberpunk"
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="spdesc">Description</Label>
              <Textarea
                id="spdesc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={3}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="spdescriptors">Style descriptors (comma-separated)</Label>
              <Input
                id="spdescriptors"
                value={descriptorsRaw}
                onChange={(e) => setDescriptorsRaw(e.target.value)}
                placeholder="cel shading, rim light, film grain"
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="spprefix">Prompt prefix</Label>
              <Input
                id="spprefix"
                value={promptPrefix}
                onChange={(e) => setPromptPrefix(e.target.value)}
                placeholder="Prepended to every prompt"
              />
            </div>
          </div>
          <DialogFooter className="gap-2">
            <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>
              Cancel
            </Button>
            <Button type="button" disabled={saving} onClick={() => void submit()}>
              {saving ? <Loader2 className="size-4 animate-spin" /> : "Create"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={detailOpen} onOpenChange={setDetailOpen}>
        <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto border-border bg-card">
          <DialogHeader>
            <DialogTitle>{active?.name}</DialogTitle>
          </DialogHeader>
          {active ? (
            <div className="space-y-4 text-sm">
              <p className="text-muted-foreground">{active.description || "—"}</p>
              <div>
                <p className="mb-2 font-medium">Descriptors</p>
                <div className="flex flex-wrap gap-1.5">
                  {(active.style_descriptors ?? []).map((d) => (
                    <Badge key={d} variant="outline">
                      {d}
                    </Badge>
                  ))}
                </div>
              </div>
              <div>
                <p className="mb-1 font-medium">Prompt prefix</p>
                <p className="rounded-md bg-muted/50 p-2 font-mono text-xs">
                  {active.prompt_prefix || "—"}
                </p>
              </div>
              {active.images?.length ? (
                <ImageGallery
                  images={active.images.map((im, i) => ({
                    src: im.path,
                    alt: `${active.name} ${i + 1}`,
                    caption: im.description,
                  }))}
                  columns={3}
                />
              ) : (
                <p className="text-muted-foreground">No reference images.</p>
              )}
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
