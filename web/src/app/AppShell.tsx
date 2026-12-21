import { Navigate, Outlet } from "@tanstack/react-router";
import { useMe } from "@/api/client";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { Skeleton } from "@/components/ui/skeleton";
import { SourcePanel } from "@/features/sources/SourcePanel";
import { useUi } from "@/stores/ui";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";

export function AppShell() {
  const { data: me, isLoading } = useMe();
  const sourceOpen = useUi((s) => s.activeLabel !== null);
  if (isLoading) return <Skeleton className="m-6 h-10 w-64" />;
  if (!me) return <Navigate to="/login" />;
  return (
    <div className="flex h-dvh flex-col">
      <TopBar />
      <ResizablePanelGroup orientation="horizontal" className="min-h-0 flex-1">
        <ResizablePanel id="sidebar" defaultSize={288} minSize={232} maxSize={420}>
          <Sidebar />
        </ResizablePanel>
        <ResizableHandle />
        <ResizablePanel id="main" minSize={420}>
          <Outlet />
        </ResizablePanel>
        {sourceOpen && (
          <>
            <ResizableHandle />
            <ResizablePanel id="source" defaultSize="36" minSize={340}>
              <SourcePanel />
            </ResizablePanel>
          </>
        )}
      </ResizablePanelGroup>
    </div>
  );
}
