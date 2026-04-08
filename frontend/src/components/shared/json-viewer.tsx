"use client";

import { ChevronDown, ChevronRight } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { cn } from "@/lib/utils";

export type JsonViewerProps = {
  data: unknown;
  title?: string;
  defaultExpanded?: boolean;
  className?: string;
};

function stringifyData(data: unknown): string {
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
}

function highlightJsonLine(line: string): ReactNode {
  const indentMatch = line.match(/^(\s*)(.*)$/);
  const indent = indentMatch?.[1] ?? "";
  const rest = indentMatch?.[2] ?? line;

  const keyMatch = rest.match(/^("(?:[^"\\]|\\.)*")\s*:\s*(.*)$/);
  if (keyMatch) {
    const [, key, after] = keyMatch;
    return (
      <>
        <span className="text-muted-foreground">{indent}</span>
        <span className="text-primary">{key}</span>
        <span className="text-muted-foreground">: </span>
        {highlightJsonValue(after)}
      </>
    );
  }

  return (
    <>
      <span className="text-muted-foreground">{indent}</span>
      {highlightJsonValue(rest)}
    </>
  );
}

function highlightJsonValue(raw: string): ReactNode {
  const v = raw.trimEnd();
  if (!v.length) {
    return <span className="text-muted-foreground">{raw}</span>;
  }

  if (v.startsWith('"')) {
    return <span className="text-emerald-400">{raw}</span>;
  }
  if (v === "true" || v === "false") {
    return <span className="text-amber-400">{raw}</span>;
  }
  if (v === "null") {
    return <span className="text-rose-400">{raw}</span>;
  }
  if (/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(v)) {
    return <span className="text-cyan-400">{raw}</span>;
  }
  return <span className="text-muted-foreground">{raw}</span>;
}

function JsonSyntax({ json }: { json: string }) {
  const lines = json.split("\n");
  return (
    <pre className="overflow-x-auto p-4 font-mono text-xs leading-relaxed">
      <code>
        {lines.map((line, i) => (
          <div key={i}>{highlightJsonLine(line)}</div>
        ))}
      </code>
    </pre>
  );
}

export function JsonViewer({
  data,
  title = "JSON",
  defaultExpanded = false,
  className,
}: JsonViewerProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const json = useMemo(() => stringifyData(data), [data]);

  return (
    <Card className={cn("overflow-hidden", className)}>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0 border-b border-border py-3">
        <CardTitle className="text-sm font-medium">{title}</CardTitle>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="gap-1 text-muted-foreground"
          onClick={() => setExpanded((e) => !e)}
          aria-expanded={expanded}
        >
          {expanded ? (
            <ChevronDown className="size-4" />
          ) : (
            <ChevronRight className="size-4" />
          )}
          {expanded ? "Collapse" : "Expand"}
        </Button>
      </CardHeader>
      {expanded ? (
        <CardContent className="p-0">
          <div className="max-h-[min(70vh,480px)] overflow-auto bg-muted/30">
            <JsonSyntax json={json} />
          </div>
        </CardContent>
      ) : null}
    </Card>
  );
}
