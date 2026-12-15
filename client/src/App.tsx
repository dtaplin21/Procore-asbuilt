import { useEffect, useState } from "react";
import { BrowserRouter } from "react-router-dom";
import { Switch, Route } from "wouter";
import { queryClient } from "./lib/queryClient";
import { QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ThemeProvider } from "@/components/theme-provider";
import { SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { AppSidebar } from "@/components/app-sidebar";
import { TouchTabBar } from "@/components/mobile/touch_tab_bar";
import { ActiveProjectProvider } from "@/contexts/active_project_context";
import { useTouchLayout } from "@/hooks/use_touch_layout";
import Dashboard from "@/pages/dashboard";
import Inspections from "@/pages/inspections";
import Objects from "@/pages/objects";
import SettingsPage from "@/pages/settings";
import WorkspaceStub from "@/pages/workspace";
import DrawingWorkspacePage from "@/pages/drawing_workspace";
import DrawingPickerPage from "@/pages/drawing_picker";
import DrawingLibraryPage from "@/pages/drawing_library";
import MasterPerceptionPage from "@/pages/testing/master_perception";
import NotFound from "@/pages/not-found";
import type { ProcoreConnection } from "@shared/schema";

import { apiUrl } from "@/lib/api/base_url";
import { apiRequest, requestJson } from "@/lib/api/http";
import { getErrorMessage } from "@/lib/errors";
import { ErrorBoundary } from "@/components/error-boundary";
import { toast } from "@/hooks/use-toast";
import { isEmbedded, notifySignInDone, signInThroughProcore } from "@/lib/procore_embed";

type ProcoreStatusResponse = {
  connected: boolean;
  last_synced_at: string | null;
  sync_status: "idle" | "syncing" | "error";
  projects_linked: number;
  error_message: string | null;
  active_company_id: number | null;
};

const PROCORE_USER_ID_STORAGE_KEY = "procore_user_id";
// The browser session is this id in localStorage, not a cookie, so an iframe reload on this origin keeps it.

function Router({ 
  procoreConnection, 
  onProcoreSync,
  onConnectProcore,
  onDisconnectProcore,
  procoreUserId,
  activeCompanyId,
  onRefreshProcoreStatus,
  onInvalidateCompanyScopedData,
}: { 
  procoreConnection: ProcoreConnection; 
  onProcoreSync: () => void;
  onConnectProcore: () => void;
  onDisconnectProcore: () => void;
  procoreUserId: string | null;
  activeCompanyId: number | null;
  onRefreshProcoreStatus: () => Promise<void>;
  onInvalidateCompanyScopedData: () => void;
}) {
  return (
    <Switch>
      <Route path="/">
        <Dashboard
          procoreConnection={procoreConnection}
          onProcoreSync={onProcoreSync}
          procoreUserId={procoreUserId ?? undefined}
        />
      </Route>
      <Route path="/inspections" component={Inspections} />
      <Route path="/objects">
        <Objects procoreUserId={procoreUserId} />
      </Route>
      <Route path="/workspace/:projectId" component={WorkspaceStub} />
      <Route path="/projects/:projectId/drawings/:drawingId/workspace" component={DrawingWorkspacePage} />
      <Route path="/projects/:projectId/drawings/manage" component={DrawingLibraryPage} />
      <Route path="/projects/:projectId/drawings" component={DrawingPickerPage} />
      <Route path="/testing/master-perception/:masterId" component={MasterPerceptionPage} />
      <Route path="/testing/master-perception" component={MasterPerceptionPage} />
      <Route path="/settings">
        <SettingsPage 
          procoreConnection={procoreConnection}
          onConnectProcore={onConnectProcore}
          onDisconnectProcore={onDisconnectProcore}
          userId={procoreUserId}
          activeCompanyId={activeCompanyId}
          onRefreshProcoreStatus={onRefreshProcoreStatus}
          onInvalidateCompanyScopedData={onInvalidateCompanyScopedData}
        />
      </Route>
      <Route component={NotFound} />
    </Switch>
  );
}

function App() {
  const [procoreConnection, setProcoreConnection] = useState<ProcoreConnection>({
    syncStatus: "idle",
    connected: false,
    projectsLinked: 0,
    errorMessage: "Not connected to Procore",
  });

  const [procoreUserId, setProcoreUserId] = useState<string | null>(null);
  const [activeCompanyId, setActiveCompanyId] = useState<number | null>(null);

  async function loadProcoreStatus(userId: string) {
    const status = await requestJson<ProcoreStatusResponse>(
      `/api/procore/status?user_id=${encodeURIComponent(userId)}`,
    );

    setProcoreUserId(status.procore_user_id ?? null);
    setActiveCompanyId(status.active_company_id ?? null);
    setProcoreConnection({
      connected: !!status.connected,
      lastSyncedAt: status.last_synced_at ?? undefined,
      syncStatus: status.sync_status ?? "idle",
      projectsLinked: status.projects_linked ?? 0,
      errorMessage: status.error_message ?? undefined,
    });
  }

  useEffect(() => {
    // Prefer URL param (OAuth callback) then fall back to localStorage.
    const sp = new URLSearchParams(window.location.search);
    const fromUrl = sp.get("user_id");
    const fromStorage = window.localStorage.getItem(PROCORE_USER_ID_STORAGE_KEY);
    const userId = (fromUrl || fromStorage || "").trim() || null;

    if (userId) {
      window.localStorage.setItem(PROCORE_USER_ID_STORAGE_KEY, userId);
      setProcoreUserId(userId);
      void loadProcoreStatus(userId);
    } else {
      setProcoreUserId(null);
      setActiveCompanyId(null);
      setProcoreConnection({
        connected: false,
        syncStatus: "idle",
        projectsLinked: 0,
        errorMessage: "Not connected to Procore",
      });
    }

    if (sp.get("procore_connected") === "true") {
      void notifySignInDone({
        userId: userId ?? "",
        companyId: sp.get("company_id"),
      });
    }
  }, []);

  const handleConnectProcore = () => {
    const url = apiUrl("/api/procore/oauth/authorize");
    void signInThroughProcore(url).then((payload) => {
      if (!isEmbedded()) return;
      const record = payload && typeof payload === "object" ? payload as { userId?: unknown } : null;
      const userId = typeof record?.userId === "string" ? record.userId.trim() : "";
      if (userId) {
        window.localStorage.setItem(PROCORE_USER_ID_STORAGE_KEY, userId);
        setProcoreUserId(userId);
      }
      window.location.reload();
    });
  };

  const handleDisconnectProcore = async () => {
    if (!procoreUserId) return;

    const qs = new URLSearchParams({ user_id: procoreUserId });
    if (activeCompanyId) qs.set("company_id", String(activeCompanyId));
    await apiRequest("POST", `/api/procore/disconnect?${qs.toString()}`);

    window.localStorage.removeItem(PROCORE_USER_ID_STORAGE_KEY);
    setProcoreUserId(null);
    setActiveCompanyId(null);
    setProcoreConnection({
      connected: false,
      syncStatus: "idle",
      projectsLinked: 0,
      errorMessage: "Not connected to Procore",
    });
  };

  const handleProcoreSync = async () => {
    if (!procoreUserId) {
      handleConnectProcore();
      return;
    }

    setProcoreConnection((prev) => ({ ...prev, syncStatus: "syncing" }));
    try {
      await apiRequest(
        "POST",
        `/api/procore/sync?user_id=${encodeURIComponent(procoreUserId)}`,
      );
      await loadProcoreStatus(procoreUserId);
    } catch (e) {
      const msg = getErrorMessage(e, "Sync failed");
      setProcoreConnection((prev) => ({
        ...prev,
        syncStatus: "error",
        errorMessage: msg,
      }));
      toast({ title: "Sync failed", description: msg, variant: "destructive" });
    }
  };

  const refreshProcoreStatus = async () => {
    if (!procoreUserId) return;
    await loadProcoreStatus(procoreUserId);
  };

  const invalidateCompanyScopedData = () => {
    // Company context influences which local projects should appear.
    // Invalidate active queries so UI refetches immediately.
    queryClient.invalidateQueries({ queryKey: ["/api/projects"] });
  };

  const sidebarStyle = {
    "--sidebar-width": "16rem",
    "--sidebar-width-icon": "3rem",
  };
  const touchLayout = useTouchLayout();

  return (
    <ThemeProvider>
      <BrowserRouter>
        <QueryClientProvider client={queryClient}>
          <ActiveProjectProvider>
            <TooltipProvider>
              <SidebarProvider style={sidebarStyle as React.CSSProperties}>
                <div className="flex h-dvh w-full" data-touch-layout={touchLayout ? "true" : "false"}>
                  {touchLayout ? null : (
                    <AppSidebar 
                      procoreConnection={procoreConnection} 
                      onProcoreSync={handleProcoreSync}
                    />
                  )}
                  <div className="flex flex-col flex-1 min-w-0">
                    <header
                      className="sticky top-0 z-50 flex h-14 items-center justify-between gap-4 border-b bg-background/95 px-4 backdrop-blur supports-[backdrop-filter]:bg-background/60"
                      style={touchLayout ? { paddingTop: "env(safe-area-inset-top)", height: "calc(3.5rem + env(safe-area-inset-top))" } : undefined}
                    >
                      {touchLayout ? (
                        <span className="text-base font-semibold">QC/QA</span>
                      ) : (
                        <SidebarTrigger data-testid="button-sidebar-toggle" />
                      )}
                    </header>
                    <main
                      className="flex-1 overflow-auto bg-muted/30"
                      style={touchLayout ? { paddingBottom: "calc(4.5rem + env(safe-area-inset-bottom))" } : undefined}
                    >
                      <ErrorBoundary>
                      <Router 
                        procoreConnection={procoreConnection}
                        onProcoreSync={handleProcoreSync}
                        onConnectProcore={handleConnectProcore}
                        onDisconnectProcore={handleDisconnectProcore}
                        procoreUserId={procoreUserId}
                        activeCompanyId={activeCompanyId}
                        onRefreshProcoreStatus={refreshProcoreStatus}
                        onInvalidateCompanyScopedData={invalidateCompanyScopedData}
                      />
                      </ErrorBoundary>
                    </main>
                    {touchLayout ? <TouchTabBar /> : null}
                  </div>
                </div>
              </SidebarProvider>
              <Toaster />
            </TooltipProvider>
          </ActiveProjectProvider>
        </QueryClientProvider>
      </BrowserRouter>
    </ThemeProvider>
  );
}

export default App;
