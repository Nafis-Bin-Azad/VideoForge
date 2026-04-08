"use client";

import { ImageIcon, Loader2, Plus, Trash2 } from "lucide-react";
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
import type { BackgroundAsset, BackgroundVariant } from "@/lib/types";

type CreateForm = {
  name: string;
  description: string;
  plate_path: string;
  fallback_prompt: string;
  tags: string;
};

type VariantForm = {
  key: string;
  plate_path: string;
  description: string;
};

const EMPTY_FORM: CreateForm = { name: "", description: "", plate_path: "", fallback_prompt: "", tags: "" };
const EMPTY_VARIANT: VariantForm = { key: "", plate_path: "", description: "" };

export default function BackgroundsPage() {
  const [backgrounds, setBackgrounds] = useState<BackgroundAsset[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<CreateForm>(EMPTY_FORM);
  const [variantForm, setVariantForm] = useState<VariantForm>(EMPTY_VARIANT);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.assets.backgrounds.list(search) as BackgroundAsset[];
      setBackgrounds(data);
    } catch {
      toast.error("Failed to load backgrounds");
    } finally {
      setLoading(false);
    }
  }, [search]);

  useEffect(() => { void load(); }, [load]);

  const handleCreate = async () => {
    if (!form.name.trim()) return toast.error("Name is required");
    setSaving(true);
    try {
      await api.assets.backgrounds.create({
        name: form.name.trim(),
        description: form.description,
        plate_path: form.plate_path,
        fallback_prompt: form.fallback_prompt,
        tags: form.tags.split(",").map((t) => t.trim()).filter(Boolean),
      });
      toast.success("Background created");
      setForm(EMPTY_FORM);
      setCreating(false);
      await load();
    } catch {
      toast.error("Failed to create background");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string, name: string) => {
    if (!confirm(`Delete background "${name}"? This cannot be undone.`)) return;
    try {
      await api.assets.backgrounds.delete(id);
      toast.success("Deleted");
      await load();
    } catch {
      toast.error("Failed to delete");
    }
  };

  const handleAddVariant = async () => {
    if (!selectedId) return;
    if (!variantForm.key.trim() || !variantForm.plate_path.trim()) {
      return toast.error("Variant key and plate path are required");
    }
    setSaving(true);
    try {
      await api.assets.backgrounds.addVariant(selectedId, {
        key: variantForm.key.trim().toLowerCase(),
        plate_path: variantForm.plate_path.trim(),
        description: variantForm.description,
      });
      toast.success("Variant added");
      setVariantForm(EMPTY_VARIANT);
      setSelectedId(null);
      await load();
    } catch {
      toast.error("Failed to add variant");
    } finally {
      setSaving(false);
    }
  };

  const selected = backgrounds.find((b) => b.background_id === selectedId) ?? null;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Background Assets"
        description="Manage canonical background plates for @bg(id) and @bg(id,variant) tokens."
      >
        <Button onClick={() => setCreating((v) => !v)}>
          <Plus className="mr-2 size-4" />
          {creating ? "Cancel" : "New Background"}
        </Button>
      </PageHeader>

      {creating ? (
        <Card>
          <CardHeader><CardTitle>Create Background</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2">
                <Label>Name *</Label>
                <Input
                  placeholder="ramen_shop or Ramen Shop at Night"
                  value={form.name}
                  onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label>Tags</Label>
                <Input
                  placeholder="interior, night, urban"
                  value={form.tags}
                  onChange={(e) => setForm((f) => ({ ...f, tags: e.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label>Canonical plate path</Label>
                <Input
                  placeholder="/path/to/background.png"
                  value={form.plate_path}
                  onChange={(e) => setForm((f) => ({ ...f, plate_path: e.target.value }))}
                />
              </div>
              <div className="space-y-2 md:col-span-2">
                <Label>Description</Label>
                <Textarea
                  placeholder="A late-night ramen counter, warm amber light, rain on the windows."
                  className="min-h-20"
                  value={form.description}
                  onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                />
              </div>
              <div className="space-y-2 md:col-span-2">
                <Label>Fallback prompt</Label>
                <Textarea
                  placeholder="ramen shop interior, night, warm lighting, rain outside, ambient steam"
                  className="min-h-20"
                  value={form.fallback_prompt}
                  onChange={(e) => setForm((f) => ({ ...f, fallback_prompt: e.target.value }))}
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

      {/* Add variant panel */}
      {selectedId && selected ? (
        <Card>
          <CardHeader>
            <CardTitle>Add Variant to "{selected.name}"</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-4 md:grid-cols-3">
              <div className="space-y-2">
                <Label>Variant key *</Label>
                <Input
                  placeholder="night, rain, dawn"
                  value={variantForm.key}
                  onChange={(e) => setVariantForm((f) => ({ ...f, key: e.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label>Plate path *</Label>
                <Input
                  placeholder="/path/to/ramen_shop_night.png"
                  value={variantForm.plate_path}
                  onChange={(e) => setVariantForm((f) => ({ ...f, plate_path: e.target.value }))}
                />
              </div>
              <div className="space-y-2">
                <Label>Description</Label>
                <Input
                  placeholder="Same location, night lighting"
                  value={variantForm.description}
                  onChange={(e) => setVariantForm((f) => ({ ...f, description: e.target.value }))}
                />
              </div>
            </div>
            <div className="flex gap-2">
              <Button onClick={handleAddVariant} disabled={saving} size="sm">
                {saving ? <Loader2 className="mr-2 size-4 animate-spin" /> : null}
                Add Variant
              </Button>
              <Button variant="outline" size="sm" onClick={() => setSelectedId(null)}>Cancel</Button>
            </div>
          </CardContent>
        </Card>
      ) : null}

      <div className="flex gap-3">
        <Input
          placeholder="Search backgrounds…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="max-w-xs"
        />
        {loading ? <Loader2 className="size-5 animate-spin text-muted-foreground self-center" /> : null}
      </div>

      {!loading && backgrounds.length === 0 ? (
        <div className="flex flex-col items-center gap-3 py-16 text-muted-foreground">
          <ImageIcon className="size-10" />
          <p>No backgrounds yet. Create one to start using @bg(id) tokens.</p>
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {backgrounds.map((bg) => (
          <Card key={bg.background_id} className="flex flex-col">
            <CardHeader className="pb-2">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <CardTitle className="text-base">{bg.name}</CardTitle>
                  <p className="mt-1 font-mono text-xs text-muted-foreground">@bg({bg.background_id.slice(0, 8)}…)</p>
                </div>
                <div className="flex gap-1">
                  <Button
                    variant="ghost" size="icon"
                    onClick={() => setSelectedId(bg.background_id === selectedId ? null : bg.background_id)}
                    title="Add variant"
                  >
                    <Plus className="size-4" />
                  </Button>
                  <Button
                    variant="ghost" size="icon"
                    onClick={() => void handleDelete(bg.background_id, bg.name)}
                  >
                    <Trash2 className="size-4 text-destructive" />
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-2 flex-1">
              {bg.description ? <p className="text-sm text-muted-foreground">{bg.description}</p> : null}
              {bg.plate_path ? (
                <p className="truncate font-mono text-xs text-muted-foreground" title={bg.plate_path}>
                  {bg.plate_path}
                </p>
              ) : (
                <p className="text-xs text-amber-400">No plate path set</p>
              )}
              {bg.tags.length > 0 ? (
                <div className="flex flex-wrap gap-1">
                  {bg.tags.map((t) => <Badge key={t} variant="outline" className="text-xs">{t}</Badge>)}
                </div>
              ) : null}
              {bg.variants.length > 0 ? (
                <div className="space-y-1">
                  <p className="text-xs font-medium text-muted-foreground">Variants</p>
                  <div className="flex flex-wrap gap-1">
                    {bg.variants.map((v: BackgroundVariant) => (
                      <Badge key={v.key} variant="secondary" className="text-xs">{v.key}</Badge>
                    ))}
                  </div>
                </div>
              ) : null}
              {bg.fallback_prompt ? (
                <p className="text-xs italic text-muted-foreground line-clamp-2">{bg.fallback_prompt}</p>
              ) : null}
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
