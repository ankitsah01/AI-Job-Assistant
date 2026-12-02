import { useState } from "react";
import { Menu, X } from "lucide-react";
import { Outlet } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../services/api";
import { Sidebar } from "./Sidebar";

interface LayoutProps {
  userEmail: string;
  onLogout: () => void;
}

export function Layout({ userEmail, onLogout }: LayoutProps) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const overviewQuery = useQuery({
    queryKey: ["dashboard", "overview"],
    queryFn: api.getOverview,
  });

  const gmailSendEnabled = overviewQuery.data?.gmail_send_enabled ?? false;

  return (
    <div className="flex min-h-screen bg-slate-50">
      <div className="hidden lg:block lg:shrink-0">
        <div className="sticky top-0 h-screen">
          <Sidebar
            userEmail={userEmail}
            gmailSendEnabled={gmailSendEnabled}
            onLogout={onLogout}
          />
        </div>
      </div>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-50 flex h-full w-64 flex-col bg-white">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="absolute right-3 top-3 rounded-md p-1 text-slate-500 hover:bg-slate-100"
              aria-label="Close navigation"
            >
              <X className="h-5 w-5" />
            </button>
            <Sidebar
              userEmail={userEmail}
              gmailSendEnabled={gmailSendEnabled}
              onLogout={onLogout}
            />
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
          <span className="text-sm font-semibold text-slate-900">AI Job Agent</span>
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100"
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>
        </header>

        <main className="flex-1 p-6 lg:p-8">
          <div className="mx-auto max-w-7xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
