import { useSyncExternalStore } from "react";
import { ClipboardCheck, Layers, LayoutDashboard, Settings } from "lucide-react";
import { Link, useLocation } from "wouter";

import {
  getInspectionsSidebarNav,
  getObjectsSidebarNav,
  subscribeWorkspaceStorage,
} from "@/lib/workspace-return-path";

function pathOnly(location: string): string {
  const query = location.indexOf("?");
  return query === -1 ? location : location.slice(0, query);
}

/**
 * Thumb-reach navigation for the iPhone and iPad shell.
 * Desktop keeps the sidebar; this bar is only mounted for touch layout.
 */
export function TouchTabBar() {
  const [location] = useLocation();
  const path = pathOnly(location);
  const nav = useSyncExternalStore(
    subscribeWorkspaceStorage,
    () =>
      JSON.stringify({
        inspections: getInspectionsSidebarNav().href,
        objects: getObjectsSidebarNav().href,
      }),
    () =>
      JSON.stringify({
        inspections: "/inspections",
        objects: "/objects",
      }),
  );
  const hrefs = JSON.parse(nav) as { inspections: string; objects: string };

  const items = [
    { title: "Dashboard", href: "/", icon: LayoutDashboard, testId: "nav-dashboard", active: path === "/" },
    {
      title: "Inspections",
      href: hrefs.inspections,
      icon: ClipboardCheck,
      testId: "nav-inspections",
      active: path === "/inspections",
    },
    {
      title: "Drawing",
      href: hrefs.objects,
      icon: Layers,
      testId: "nav-objects",
      active: path === "/objects",
    },
    {
      title: "Settings",
      href: "/settings",
      icon: Settings,
      testId: "nav-settings",
      active: path === "/settings",
    },
  ];

  return (
    <nav
      aria-label="Primary"
      data-testid="touch-tab-bar"
      className="fixed inset-x-0 bottom-0 z-50 border-t border-border bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80"
      style={{ paddingBottom: "env(safe-area-inset-bottom)" }}
    >
      <ul className="grid grid-cols-4">
        {items.map((item) => (
          <li key={item.testId}>
            <Link
              href={item.href}
              data-testid={item.testId}
              aria-current={item.active ? "page" : undefined}
              className={`flex min-h-16 touch-manipulation flex-col items-center justify-center gap-1 px-1 text-xs font-medium ${
                item.active ? "text-primary" : "text-muted-foreground"
              }`}
            >
              <item.icon className="h-6 w-6" />
              <span>{item.title}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
