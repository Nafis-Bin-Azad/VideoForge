"use client";

import { FolderSearch, Loader2, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, PageHeader } from "@/components/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api } from "@/lib/api";
import type { LoRAEntry } from "@/lib/types";

export default function LorasPage() {
  const [items, setItems] = useState<LoRAEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [trainOpen, setTrainOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const [active, setActive] = useState<LoRAEntry | null>(null);
  const [form, setForm] = useState({
    name: "",
    dataset_path: "",
    base_model: "",
    training_steps: "1000",
    network_rank: "32",
  });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = (await api.assets.loras.list()) as LoRAEntry[];
      setItems(Array.isArray(res) ? res : []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load LoRAs.");
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const scan = async () => {
    setScanning(true);
    try {
      const res = (await api.assets.loras.scan()) as {
        discovered: number;
        loras: unknown[];
      };
      toast.success(`Scan complete: ${res.discovered ?? 0} file(s) discovered.`);
      await load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Scan failed.");
    } finally {
      setScanning(false);
    }
  };

  const train = async () => {
    if (!form.name.trim() || !form.dataset_path.trim()) {
      toast.error("Name and dataset path are required.");
      return;
    }
    setSubmitting(true);
    try {
      await api.jobs.create({
        job_type: "lora_training",
        stage: "lora_training",
        parameters: {
          name: form.name.trim(),
          dataset_path: form.dataset_path.trim(),
          base_model: form.base_model.trim(),
          training_steps: Number.parseInt(form.training_steps, 10) || 1000,
          network_rank: Number.parseInt(form.network_rank, 10) || 32,
        },
      });
      toast.success("LoRA training job queued.");
      setTrainOpen(false);
      setForm({
        name: "",
        dataset_path: "",
        base_model: "",
        training_steps: "1000",
        network_rank: "32",
      });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not queue training.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        title="LoRAs"
        description="Registered adapters, triggers, and local training jobs."
      >
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            className="gap-2"
            disabled={scanning}
            onClick={() => void scan()}
          >
            {scanning ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <FolderSearch className="size-4" />
            )}
            Scan Folders
          </Button>
          <Button
            type="button"
            className="gap-2"
            onClick={() => setTrainOpen(true)}
          >
            <Plus className="size-4" />
            Train New LoRA
          </Button>
        </div>
      </PageHeader>

      <div className="overflow-hidden rounded-lg border border-border">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Name</TableHead>
              <TableHead>Filename</TableHead>
              <TableHead>Model family</TableHead>
              <TableHead>Trigger words</TableHead>
              <TableHead className="tabular-nums">Strength</TableHead>
              <TableHead>Tags</TableHead>
              <TableHead>Trained locally</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              Array.from({ length: 5 }).map((_, i) => (
                <TableRow key={i}>
                  <TableCell colSpan={7}>
                    <Skeleton className="h-8 w-full" />
                  </TableCell>
                </TableRow>
              ))
            ) : items.length === 0 ? (
              <TableRow>
                <TableCell colSpan={7} className="p-0">
                  <EmptyState
                    icon={<FolderSearch />}
                    title="No LoRAs registered"
                    description="Scan your LoRA folders or queue a training job."
                  />
                </TableCell>
              </TableRow>
            ) : (
              items.map((row) => (
                <TableRow
                  key={row.lora_id || row.path}
                  className="cursor-pointer"
                  onClick={() => {
                    setActive(row);
                    setDetailOpen(true);
                  }}
                >
                  <TableCell className="font-medium">{row.name}</TableCell>
                  <TableCell className="max-w-[180px] truncate font-mono text-xs">
                    {row.filename}
                  </TableCell>
                  <TableCell>{row.model_family || "—"}</TableCell>
                  <TableCell>
                    <div className="flex max-w-[200px] flex-wrap gap-1">
                      {(row.trigger_words ?? []).slice(0, 6).map((w) => (
                        <Badge key={w} variant="outline" className="text-[10px] font-normal">
                          {w}
                        </Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell className="tabular-nums text-xs">
                    {row.default_strength?.toFixed(2) ?? "—"}
                  </TableCell>
                  <TableCell>
                    <div className="flex max-w-[200px] flex-wrap gap-1">
                      {(row.tags ?? []).slice(0, 6).map((t) => (
                        <Badge key={t} variant="secondary" className="text-[10px]">
                          {t}
                        </Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell>
                    {row.trained_locally ? (
                      <Badge className="bg-emerald-500/20 text-emerald-400">Yes</Badge>
                    ) : (
                      <Badge variant="outline">No</Badge>
                    )}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>

      <Dialog open={trainOpen} onOpenChange={setTrainOpen}>
        <DialogContent className="border-border bg-card sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Train new LoRA</DialogTitle>
          </DialogHeader>
          <div className="grid gap-4 py-2">
            <div className="grid gap-2">
              <Label htmlFor="lname">Name</Label>
              <Input
                id="lname"
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="ldataset">Dataset path</Label>
              <Input
                id="ldataset"
                value={form.dataset_path}
                onChange={(e) =>
                  setForm((f) => ({ ...f, dataset_path: e.target.value }))
                }
                placeholder="Absolute or workspace path"
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="lbase">Base model</Label>
              <Input
                id="lbase"
                value={form.base_model}
                onChange={(e) =>
                  setForm((f) => ({ ...f, base_model: e.target.value }))
                }
              />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="grid gap-2">
                <Label htmlFor="lsteps">Training steps</Label>
                <Input
                  id="lsteps"
                  inputMode="numeric"
                  value={form.training_steps}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, training_steps: e.target.value }))
                  }
                />
              </div>
              <div className="grid gap-2">
                <Label htmlFor="lrank">Network rank</Label>
                <Input
                  id="lrank"
                  inputMode="numeric"
                  value={form.network_rank}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, network_rank: e.target.value }))
                  }
                />
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setTrainOpen(false)}>
              Cancel
            </Button>
            <Button type="button" disabled={submitting} onClick={() => void train()}>
              {submitting ? <Loader2 className="size-4 animate-spin" /> : "Queue training"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={detailOpen} onOpenChange={setDetailOpen}>
        <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto border-border bg-card">
          <DialogHeader>
            <DialogTitle>{active?.name}</DialogTitle>
          </DialogHeader>
          {active ? (
            <div className="space-y-3 text-sm">
              <div>
                <p className="text-muted-foreground">Filename</p>
                <p className="font-mono text-xs break-all">{active.filename}</p>
              </div>
              <div>
                <p className="text-muted-foreground">Path</p>
                <p className="font-mono text-xs break-all">{active.path}</p>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <p className="text-muted-foreground">Model family</p>
                  <p>{active.model_family || "—"}</p>
                </div>
                <div>
                  <p className="text-muted-foreground">Strength</p>
                  <p className="tabular-nums">{active.default_strength}</p>
                </div>
              </div>
              <div>
                <p className="mb-1 text-muted-foreground">Trigger words</p>
                <div className="flex flex-wrap gap-1">
                  {(active.trigger_words ?? []).map((w) => (
                    <Badge key={w} variant="outline">
                      {w}
                    </Badge>
                  ))}
                </div>
              </div>
              <div>
                <p className="mb-1 text-muted-foreground">Tags</p>
                <div className="flex flex-wrap gap-1">
                  {(active.tags ?? []).map((t) => (
                    <Badge key={t} variant="secondary">
                      {t}
                    </Badge>
                  ))}
                </div>
              </div>
              <div>
                <p className="text-muted-foreground">Trained locally</p>
                {active.trained_locally ? (
                  <Badge className="bg-emerald-500/20 text-emerald-400">Yes</Badge>
                ) : (
                  <Badge variant="outline">No</Badge>
                )}
              </div>
              {active.description ? (
                <p className="text-muted-foreground">{active.description}</p>
              ) : null}
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
