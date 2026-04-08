"use client";

import { Bot, CheckCircle2, ClipboardCopy, HelpCircle, Terminal } from "lucide-react";
import { useState } from "react";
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
import { Separator } from "@/components/ui/separator";

const CLI_COMMANDS = [
  "scan-trends",
  "research-topic",
  "generate-ideas",
  "create-project",
  "render-project",
  "status",
  "retry",
  "resume",
  "cancel",
  "nightly-run",
  "morning-report",
  "train-lora",
  "list-loras",
  "list-style-packs",
] as const;

const RECENT_PLACEHOLDER = [
  "[12:02] openclaw · scan-trends — dry run",
  "[11:58] openclaw · morning-report — completed",
  "[11:40] openclaw · render-project — queued",
];

export default function OpenClawPage() {
  const [configured] = useState(false);

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(`atf ${text}`);
      toast.success(`Copied: atf ${text}`);
    } catch {
      toast.error("Clipboard failed");
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        title="OpenClaw Integration"
        description="Expose VideoForge to OpenClaw agents with CLI parity and packaged skills."
      />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="border-border/80 bg-card/50">
          <CardHeader className="flex flex-row items-start gap-3 space-y-0">
            <Bot className="mt-1 size-5 text-primary" />
            <div className="flex-1">
              <CardTitle>Connection Status</CardTitle>
              <CardDescription>OpenClaw bridge and auth are opt-in.</CardDescription>
            </div>
            <Badge variant={configured ? "default" : "secondary"}>
              {configured ? "Connected" : "Not Configured"}
            </Badge>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex items-center gap-2 text-sm">
              {configured ? (
                <CheckCircle2 className="size-4 text-emerald-400" />
              ) : (
                <HelpCircle className="size-4 text-muted-foreground" />
              )}
              <span className="text-muted-foreground">
                {configured
                  ? "Session active — commands route to this workspace."
                  : "Set OPENCLAW / ATF bridge env vars to enable remote control."}
              </span>
            </div>
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card/50">
          <CardHeader className="flex flex-row items-start gap-3 space-y-0">
            <Terminal className="mt-1 size-5 text-accent" />
            <div>
              <CardTitle>CLI Commands Reference</CardTitle>
              <CardDescription>Copy-paste ready (prefixed with atf).</CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <ul className="grid gap-2 sm:grid-cols-2">
              {CLI_COMMANDS.map((cmd) => (
                <li
                  key={cmd}
                  className="flex items-center justify-between gap-2 rounded-md border border-border/60 bg-muted/15 px-2 py-1.5 font-mono text-xs"
                >
                  <span className="truncate">{cmd}</span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-7 shrink-0"
                    onClick={() => void copy(cmd)}
                    aria-label={`Copy ${cmd}`}
                  >
                    <ClipboardCopy className="size-3.5" />
                  </Button>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card/50 lg:col-span-2">
          <CardHeader>
            <CardTitle>Skill Package</CardTitle>
            <CardDescription>
              Register this skill in OpenClaw so agents know when to orchestrate ATF.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline" className="font-mono">
                video_forge
              </Badge>
              <span className="text-muted-foreground">Skill name</span>
            </div>
            <Separator />
            <p className="leading-relaxed text-foreground">
                End-to-end trend scanning, research, story ideation, Wan2GP rendering, and
              reporting. Use when the user wants automated video pipelines, trend-driven concepts,
              or batch renders inside this repo.
            </p>
            <p className="text-xs text-muted-foreground">
              When to use: multi-step creative production, scheduled nightly runs, or agent-driven
              retries against existing jobs.
            </p>
          </CardContent>
        </Card>

        <Card className="border-border/80 bg-card/50 lg:col-span-2">
          <CardHeader>
            <CardTitle>Recent Actions</CardTitle>
            <CardDescription>
              OpenClaw-triggered actions will stream here when the bridge is connected.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="max-h-48 overflow-auto rounded-lg border border-border/60 bg-muted/20 p-4 font-mono text-xs leading-relaxed text-muted-foreground">
              {RECENT_PLACEHOLDER.join("\n")}
            </pre>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
