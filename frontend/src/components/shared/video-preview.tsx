"use client";

import { useMemo } from "react";

import { cn } from "@/lib/utils";

function guessVideoType(src: string): string | undefined {
  const path = src.split("?")[0]?.toLowerCase() ?? "";
  if (path.endsWith(".webm")) return "video/webm";
  if (path.endsWith(".mp4")) return "video/mp4";
  if (path.endsWith(".mkv")) return "video/x-matroska";
  return undefined;
}

export type VideoPreviewProps = {
  src: string;
  poster?: string;
  className?: string;
};

export function VideoPreview({ src, poster, className }: VideoPreviewProps) {
  const type = useMemo(() => guessVideoType(src), [src]);

  return (
    <video
      key={src}
      className={cn(
        "w-full max-w-full overflow-hidden rounded-lg border border-border bg-black/40",
        className
      )}
      controls
      playsInline
      poster={poster}
      preload="metadata"
    >
      <source src={src} type={type} />
    </video>
  );
}
