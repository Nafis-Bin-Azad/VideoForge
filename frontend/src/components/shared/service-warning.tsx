"use client";

import { AlertTriangle, Settings, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { usePathname } from "next/navigation";

import { useServiceHealth, type FeatureCheck } from "@/contexts/service-health-context";
import { Button } from "@/components/ui/button";

export interface ServiceWarningProps {
  featureOverride?: string;
}

export function ServiceWarning({ featureOverride }: ServiceWarningProps) {
  const [dismissed, setDismissed] = useState(false);
  const pathname = usePathname();
  const { isFeatureAvailable, featureKeyForPath, backendOnline, loading } = useServiceHealth();

  if (dismissed || loading) return null;

  const featureKey = featureOverride
    ? (featureOverride as Parameters<typeof isFeatureAvailable>[0])
    : featureKeyForPath(pathname);

  if (!featureKey) return null;

  let check: FeatureCheck;
  if (!backendOnline) {
    check = { available: false, reasons: ["Backend is offline — start it from Settings"] };
  } else {
    check = isFeatureAvailable(featureKey);
  }

  if (check.available) return null;

  return (
    <div className="mb-4 flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-400" />
      <div className="flex-1 space-y-1">
        <p className="text-sm text-amber-300">
          Some features on this page are unavailable
        </p>
        <ul className="list-inside list-disc text-xs text-amber-200/80">
          {check.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        <Link href="/settings" className="inline-flex items-center gap-1 text-xs text-amber-300 underline underline-offset-2 hover:text-amber-200">
          <Settings className="size-3" /> Go to Settings
        </Link>
      </div>
      <Button
        variant="ghost"
        size="icon"
        className="size-6 shrink-0 text-amber-400 hover:text-amber-200"
        onClick={() => setDismissed(true)}
      >
        <X className="size-3.5" />
      </Button>
    </div>
  );
}
