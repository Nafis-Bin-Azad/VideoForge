"use client";

import {
  Bot,
  Briefcase,
  BookOpen,
  FileBarChart,
  Film,
  FolderKanban,
  Gauge,
  ImageIcon,
  Layers,
  LayoutGrid,
  LayoutTemplate,
  Lightbulb,
  Mic,
  Palette,
  Rocket,
  Search,
  Settings,
  TrendingUp,
  Users,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { useServiceHealth } from "@/contexts/service-health-context";
import { cn } from "@/lib/utils";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
};

type NavGroup = {
  title: string;
  items: NavItem[];
};

const NAV_GROUPS: NavGroup[] = [
  {
    title: "Create",
    items: [
      { label: "Create Scene", href: "/create-scene", icon: Film },
      { label: "Dashboard", href: "/", icon: Gauge },
    ],
  },
  {
    title: "Full Story",
    items: [
      { label: "Story Lab", href: "/story-lab", icon: BookOpen },
      { label: "Ideas", href: "/ideas", icon: Lightbulb },
      { label: "Projects", href: "/projects", icon: FolderKanban },
    ],
  },
  {
    title: "Assets",
    items: [
      { label: "Characters", href: "/characters", icon: Users },
      { label: "Backgrounds", href: "/backgrounds", icon: ImageIcon },
      { label: "Voices", href: "/voices", icon: Mic },
      { label: "Style Packs", href: "/style-packs", icon: Palette },
      { label: "LoRAs", href: "/loras", icon: Layers },
    ],
  },
  {
    title: "Research",
    items: [
      { label: "Trends", href: "/trends", icon: TrendingUp },
      { label: "Research", href: "/research", icon: Search },
    ],
  },
  {
    title: "System",
    items: [
      { label: "Jobs", href: "/jobs", icon: Briefcase },
      { label: "Templates", href: "/templates", icon: LayoutTemplate },
      { label: "Automation", href: "/automation", icon: LayoutGrid },
      { label: "OpenClaw", href: "/openclaw", icon: Bot },
      { label: "Reports", href: "/reports", icon: FileBarChart },
      { label: "Setup", href: "/setup", icon: Rocket },
      { label: "Settings", href: "/settings", icon: Settings },
    ],
  },
];

function NavLink({ item }: { item: NavItem }) {
  const pathname = usePathname();
  const { isFeatureAvailable, featureKeyForPath, backendOnline } = useServiceHealth();

  const active =
    pathname === item.href ||
    (item.href !== "/" && pathname.startsWith(item.href));
  const Icon = item.icon;

  const featureKey = featureKeyForPath(item.href);
  const check = featureKey ? isFeatureAvailable(featureKey) : null;

  // Dashboard and Settings/Setup are always accessible
  const alwaysAccessible = item.href === "/" || item.href === "/settings" || item.href === "/setup";
  const disabled = !alwaysAccessible && (!backendOnline || (check !== null && !check.available));

  const reasons = !backendOnline
    ? ["Backend is offline"]
    : check?.reasons ?? [];

  const linkContent = (
    <>
      <Icon className="size-4 shrink-0 opacity-80" aria-hidden />
      <span>{item.label}</span>
    </>
  );

  if (active) {
    return (
      <div className="mx-2 mb-0.5 rounded-lg bg-gradient-to-r from-primary/60 to-accent/50 p-px">
        <Link
          href={item.href}
          className="flex items-center gap-3 rounded-[calc(var(--radius)-1px)] px-3 py-2 text-sm font-medium transition-colors"
          style={{ background: "var(--secondary)", color: "var(--primary)" }}
        >
          <Icon className="size-4 shrink-0 opacity-90" aria-hidden />
          <span>{item.label}</span>
        </Link>
      </div>
    );
  }

  if (disabled) {
    const tooltipText = reasons.length > 0
      ? reasons.join(". ") + " — go to Settings to resolve"
      : "Service unavailable";

    return (
      <Tooltip>
        <TooltipTrigger
          render={
            <span
              className={cn(
                "mx-2 mb-0.5 flex items-center gap-3 rounded-lg px-3 py-2 text-sm",
                "cursor-not-allowed opacity-40 select-none",
              )}
              style={{ color: "var(--muted-foreground)" }}
            />
          }
        >
          {linkContent}
        </TooltipTrigger>
        <TooltipContent side="right" className="max-w-60 text-xs">
          {tooltipText}
        </TooltipContent>
      </Tooltip>
    );
  }

  return (
    <Link
      href={item.href}
      className={cn(
        "mx-2 mb-0.5 flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
        "hover:bg-secondary/60",
      )}
      style={{ color: "var(--secondary-foreground)" }}
    >
      {linkContent}
    </Link>
  );
}

export function Sidebar() {
  return (
    <aside
      className="fixed left-0 top-0 flex h-screen w-56 flex-col border-r"
      style={{ background: "var(--sidebar)", borderColor: "var(--border)" }}
    >
      <div className="border-b p-4" style={{ borderColor: "var(--border)" }}>
        <h1 className="text-lg font-bold" style={{ color: "var(--primary)" }}>
          VideoForge
        </h1>
        <p className="mt-1 text-xs" style={{ color: "var(--muted-foreground)" }}>
          AI Video Studio
        </p>
      </div>
      <nav className="flex-1 overflow-y-auto py-2">
        {NAV_GROUPS.map((group) => (
          <div key={group.title} className="mb-2">
            <div
              className="mx-3 mb-1 mt-2 text-[10px] font-semibold uppercase tracking-wider"
              style={{ color: "var(--muted-foreground)" }}
            >
              {group.title}
            </div>
            {group.items.map((item) => (
              <NavLink key={item.href} item={item} />
            ))}
          </div>
        ))}
      </nav>
      <div
        className="border-t p-3 text-xs"
        style={{ borderColor: "var(--border)", color: "var(--muted-foreground)" }}
      >
        v0.1.0
      </div>
    </aside>
  );
}
