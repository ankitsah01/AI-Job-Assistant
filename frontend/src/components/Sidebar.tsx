import {
  Bot,
  Briefcase,
  CheckCircle2,
  ClipboardList,
  FileText,
  FileUp,
  LayoutDashboard,
  LogOut,
  Mail,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { NavLink } from "react-router-dom";

interface SidebarProps {
  userEmail: string;
  gmailSendEnabled: boolean;
  onLogout: () => void;
}

const navItems = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/jobs", label: "Job Opportunities", icon: Briefcase },
  { to: "/pdf-apply", label: "PDF Bulk Apply", icon: FileUp },
  { to: "/gmail", label: "Gmail Inbox", icon: Mail },
  { to: "/matching", label: "AI Job Matching", icon: Sparkles },
  { to: "/approvals", label: "Pending Approvals", icon: CheckCircle2 },
  { to: "/resumes", label: "Resume Manager", icon: FileText },
  { to: "/applications", label: "Application Tracker", icon: ClipboardList },
  { to: "/templates", label: "Email Templates", icon: Send },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Sidebar({ userEmail, gmailSendEnabled, onLogout }: SidebarProps) {
  return (
    <aside className="flex h-full w-64 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-3 border-b border-slate-200 px-5 py-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-white">
          <Bot className="h-5 w-5" />
        </div>
        <div>
          <p className="text-sm font-semibold text-slate-900">AI Job Agent</p>
          <p className="text-xs text-slate-500">Approval-First Automation</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-brand-50 text-brand-700"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="border-t border-slate-200 p-4">
        <div className="mb-3 flex items-center gap-2 rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">
          <ShieldCheck
            className={`h-4 w-4 shrink-0 ${
              gmailSendEnabled ? "text-emerald-600" : "text-amber-600"
            }`}
          />
          <span>
            Gmail Send:{" "}
            <strong className="font-semibold text-slate-800">
              {gmailSendEnabled ? "Approval-Gated" : "Disabled"}
            </strong>
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-xs text-slate-500" title={userEmail}>
            {userEmail}
          </span>
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900"
          >
            <LogOut className="h-3.5 w-3.5" />
            Logout
          </button>
        </div>
      </div>
    </aside>
  );
}
