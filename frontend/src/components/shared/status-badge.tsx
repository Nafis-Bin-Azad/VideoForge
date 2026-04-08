"use client";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

function normalizeStatus(status: string): string {
  return status.trim().toLowerCase().replace(/\s+/g, "_");
}

function getStatusClasses(status: string): string {
  const s = normalizeStatus(status);
  if (s === "completed" || s === "success") {
    return "border-transparent bg-emerald-500/20 text-emerald-400";
  }
  if (s === "running" || s === "in_progress") {
    return "border-transparent bg-blue-500/20 text-blue-400";
  }
  if (s === "queued" || s === "pending") {
    return "border-transparent bg-amber-500/20 text-amber-400";
  }
  if (s === "failed" || s === "error") {
    return "border-transparent bg-red-500/20 text-red-400";
  }
  if (s === "cancelled" || s === "canceled") {
    return "border-transparent bg-gray-500/20 text-gray-400";
  }
  return "border-transparent bg-muted text-muted-foreground";
}

function formatStatusLabel(status: string): string {
  return status
    .replace(/_/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase())
    .join(" ");
}

export type StatusBadgeProps = {
  status: string;
  className?: string;
};

export function StatusBadge({ status, className }: StatusBadgeProps) {
  return (
    <Badge
      variant="outline"
      className={cn(getStatusClasses(status), className)}
    >
      {formatStatusLabel(status)}
    </Badge>
  );
}
