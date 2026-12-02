import { useQuery } from "@tanstack/react-query";
import {
  Briefcase,
  CalendarCheck,
  CheckCircle2,
  MailCheck,
  Percent,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { MetricCard } from "../components/MetricCard";
import { api } from "../services/api";

export function OverviewPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["dashboard", "overview"],
    queryFn: api.getOverview,
  });

  if (isLoading) {
    return <p className="text-sm text-slate-500">Loading dashboard metrics...</p>;
  }

  if (error || !data) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        Failed to load dashboard overview.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Overview</h1>
          <p className="text-sm text-slate-500">
            Real-time job discovery, matching, approval queue, and application tracking.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
              data.gmail_connected
                ? "bg-emerald-50 text-emerald-700"
                : "bg-slate-100 text-slate-700"
            }`}
          >
            Gmail: {data.gmail_connected ? "Connected" : "Not Connected (Phase 2)"}
          </span>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
              data.gmail_send_enabled
                ? "bg-emerald-50 text-emerald-700"
                : "bg-amber-50 text-amber-800"
            }`}
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            {data.gmail_send_enabled
              ? `Approval-Gated Send Active (${data.sent_today}/${data.daily_send_limit} today)`
              : "Sending Disabled in .env"}
          </span>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <MetricCard
          label="Total Jobs Discovered"
          value={data.total_jobs_discovered}
          icon={Briefcase}
          tone="default"
        />
        <MetricCard
          label="Relevant Jobs"
          value={data.relevant_jobs}
          sublabel="Score >= 60"
          icon={Sparkles}
          tone="indigo"
        />
        <MetricCard
          label="Pending Approvals"
          value={data.pending_approvals}
          sublabel="Requires explicit approval"
          icon={CheckCircle2}
          tone="amber"
        />
        <MetricCard
          label="Applications Sent"
          value={data.applications_sent}
          sublabel={`Daily cap: ${data.sent_today} / ${data.daily_send_limit}`}
          icon={MailCheck}
          tone="emerald"
        />
        <MetricCard
          label="Interview Invitations"
          value={data.interview_invitations}
          icon={CalendarCheck}
          tone="emerald"
        />
        <MetricCard
          label="Response Rate"
          value={`${data.response_rate}%`}
          icon={Percent}
          tone="indigo"
        />
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-base font-semibold text-slate-900">Recent Audit Logs</h2>
        <p className="mt-1 text-xs text-slate-500">
          Every login, profile update, approval hash, and send check is logged here.
        </p>

        {data.recent_audit_logs.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">No audit events recorded yet.</p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-xs uppercase text-slate-500">
                  <th className="py-2 pr-4">Action</th>
                  <th className="py-2 pr-4">Actor</th>
                  <th className="py-2 pr-4">Entity</th>
                  <th className="py-2">Timestamp</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.recent_audit_logs.map((log) => (
                  <tr key={log.id}>
                    <td className="py-2.5 pr-4 font-medium text-slate-800">{log.action}</td>
                    <td className="py-2.5 pr-4 text-slate-600">{log.actor}</td>
                    <td className="py-2.5 pr-4 text-slate-600">
                      {log.entity_type}
                      {log.entity_id ? ` #${log.entity_id}` : ""}
                    </td>
                    <td className="py-2.5 text-xs text-slate-500">
                      {new Date(log.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
