"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

export type ServiceLevel = "ok" | "degraded" | "offline" | "unknown";

export interface ServiceInfo {
  status: string;
  detail?: string;
  level: ServiceLevel;
}

export type ServiceMap = Record<string, ServiceInfo>;

export interface FeatureCheck {
  available: boolean;
  reasons: string[];
}

type FeatureKey =
  | "create_scene"
  | "story_lab"
  | "ideas"
  | "projects"
  | "characters"
  | "style_packs"
  | "loras"
  | "trends"
  | "research"
  | "jobs"
  | "templates"
  | "automation"
  | "openclaw"
  | "reports"
  | "setup"
  | "settings";

type RequirementEntry = { all?: string[]; oneOf?: string[] };

const FEATURE_REQUIREMENTS: Record<FeatureKey, RequirementEntry> = {
  create_scene: { all: ["wangp", "ffmpeg", "codex_auth", "wan_models", "ltx_models"] },
  story_lab:    { all: ["codex_auth"] },
  ideas:        { all: ["codex_auth"] },
  projects:     {},
  characters:   {},
  style_packs:  {},
  loras:        {},
  trends:       { all: ["codex_auth"] },
  research:     { all: ["codex_auth"] },
  jobs:         {},
  templates:    {},
  automation:   {},
  openclaw:     {},
  reports:      { all: ["codex_auth"] },
  setup:        {},
  settings:     {},
};

const LABEL: Record<string, string> = {
  wangp: "Wan2GP",
  ffmpeg: "FFmpeg",
  codex_auth: "Codex Auth",
  wan_models: "Z-Image Model",
  ltx_models: "LTX Model",
};

function friendlyName(key: string): string {
  return LABEL[key] ?? key;
}

interface ServiceHealthCtx {
  services: ServiceMap;
  backendOnline: boolean;
  loading: boolean;
  refresh: () => Promise<void>;
  isFeatureAvailable: (feature: FeatureKey) => FeatureCheck;
  featureKeyForPath: (path: string) => FeatureKey | null;
}

const ServiceHealthContext = createContext<ServiceHealthCtx>({
  services: {},
  backendOnline: false,
  loading: true,
  refresh: async () => {},
  isFeatureAvailable: () => ({ available: true, reasons: [] }),
  featureKeyForPath: () => null,
});

export function useServiceHealth() {
  return useContext(ServiceHealthContext);
}

const PATH_TO_FEATURE: Record<string, FeatureKey> = {
  "/create-scene": "create_scene",
  "/story-lab": "story_lab",
  "/ideas": "ideas",
  "/projects": "projects",
  "/characters": "characters",
  "/style-packs": "style_packs",
  "/loras": "loras",
  "/trends": "trends",
  "/research": "research",
  "/jobs": "jobs",
  "/templates": "templates",
  "/automation": "automation",
  "/openclaw": "openclaw",
  "/reports": "reports",
  "/setup": "setup",
  "/settings": "settings",
};

const POLL_INTERVAL_MS = 30_000;

export function ServiceHealthProvider({ children }: { children: ReactNode }) {
  const [services, setServices] = useState<ServiceMap>({});
  const [backendOnline, setBackendOnline] = useState(false);
  const [loading, setLoading] = useState(true);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchServices = useCallback(async () => {
    try {
      const healthRes = await fetch("/api/start-backend");
      const healthData = (await healthRes.json()) as { running: boolean };
      setBackendOnline(healthData.running);

      if (!healthData.running) {
        setServices({});
        return;
      }

      const res = await fetch("/api/admin/services", {
        signal: AbortSignal.timeout(5_000),
      });
      if (res.ok) {
        const data = (await res.json()) as { services: ServiceMap };
        setServices(data.services ?? {});
      }
    } catch {
      setBackendOnline(false);
      setServices({});
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchServices();
    intervalRef.current = setInterval(() => void fetchServices(), POLL_INTERVAL_MS);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchServices]);

  const isFeatureAvailable = useCallback(
    (feature: FeatureKey): FeatureCheck => {
      if (!backendOnline) {
        return { available: false, reasons: ["Backend is offline"] };
      }

      const reqs = FEATURE_REQUIREMENTS[feature];
      if (!reqs) return { available: true, reasons: [] };

      const reasons: string[] = [];

      if (reqs.all) {
        for (const svc of reqs.all) {
          const info = services[svc];
          if (!info || info.level === "offline") {
            reasons.push(`${friendlyName(svc)} is not running`);
          }
        }
      }

      if (reqs.oneOf) {
        const anyOk = reqs.oneOf.some((svc) => {
          const info = services[svc];
          return info && info.level !== "offline";
        });
        if (!anyOk) {
          const names = reqs.oneOf.map(friendlyName).join(" or ");
          reasons.push(`Requires ${names}`);
        }
      }

      return { available: reasons.length === 0, reasons };
    },
    [backendOnline, services],
  );

  const featureKeyForPath = useCallback((path: string): FeatureKey | null => {
    return PATH_TO_FEATURE[path] ?? null;
  }, []);

  const value = useMemo<ServiceHealthCtx>(
    () => ({
      services,
      backendOnline,
      loading,
      refresh: fetchServices,
      isFeatureAvailable,
      featureKeyForPath,
    }),
    [services, backendOnline, loading, fetchServices, isFeatureAvailable, featureKeyForPath],
  );

  return (
    <ServiceHealthContext.Provider value={value}>
      {children}
    </ServiceHealthContext.Provider>
  );
}
