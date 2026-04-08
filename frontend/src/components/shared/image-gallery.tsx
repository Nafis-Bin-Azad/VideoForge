"use client";

import { useState } from "react";

import {
  Dialog,
  DialogContent,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

export type GalleryImage = {
  src: string;
  alt: string;
  caption?: string;
};

export type ImageGalleryProps = {
  images: GalleryImage[];
  columns?: number;
  className?: string;
};

export function ImageGallery({
  images,
  columns = 3,
  className,
}: ImageGalleryProps) {
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  const active = images[activeIndex];

  return (
    <>
      <div
        className={cn("grid gap-4", className)}
        style={{
          gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
        }}
      >
        {images.map((img, index) => (
          <figure key={`${img.src}-${index}`} className="space-y-2">
            <button
              type="button"
              className="group relative block w-full overflow-hidden rounded-lg border border-border bg-muted/30 ring-offset-background transition hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              onClick={() => {
                setActiveIndex(index);
                setOpen(true);
              }}
            >
              <img
                src={img.src}
                alt={img.alt}
                className="aspect-video w-full object-cover transition group-hover:scale-[1.02]"
                loading="lazy"
              />
            </button>
            {img.caption ? (
              <figcaption className="text-center text-xs text-muted-foreground">
                {img.caption}
              </figcaption>
            ) : null}
          </figure>
        ))}
      </div>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          className="max-w-4xl border-border bg-card p-2 sm:p-4"
          showCloseButton
        >
          <DialogTitle className="sr-only">
            {active ? active.alt : "Image preview"}
          </DialogTitle>
          {active ? (
            <div className="flex max-h-[80vh] w-full items-center justify-center overflow-auto">
              <img
                src={active.src}
                alt={active.alt}
                className="max-h-[75vh] w-auto max-w-full rounded-md object-contain"
              />
            </div>
          ) : null}
          {active?.caption ? (
            <p className="px-1 text-center text-sm text-muted-foreground">
              {active.caption}
            </p>
          ) : null}
        </DialogContent>
      </Dialog>
    </>
  );
}
