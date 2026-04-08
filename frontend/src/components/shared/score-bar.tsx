"use client";

import { cn } from "@/lib/utils";

export type ScoreBarProps = {
  label: string;
  value: number;
  maxValue?: number;
  className?: string;
};

export function ScoreBar({
  label,
  value,
  maxValue = 10,
  className,
}: ScoreBarProps) {
  const clamped = Math.min(Math.max(value, 0), maxValue);
  const pct = maxValue > 0 ? (clamped / maxValue) * 100 : 0;

  return (
    <div className={cn("flex w-full items-center gap-3", className)}>
      <span className="min-w-0 shrink text-sm text-muted-foreground">
        {label}
      </span>
      <div className="relative h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-gradient-to-r from-primary to-accent transition-[width] duration-300"
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="shrink-0 tabular-nums text-sm font-medium text-foreground">
        {clamped.toFixed(1)}
      </span>
    </div>
  );
}
