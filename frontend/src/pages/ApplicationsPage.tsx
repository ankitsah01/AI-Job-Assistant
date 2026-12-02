import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, ExternalLink } from "lucide-react";
import { api } from "../services/api";

const TRACKER_STATUSES = [
  "all",
  "Pending Approval",
  "Approved",
  "Sent",
  "Replied",
  "Interview Scheduled",
  "Rejected",
  "No Response",
  "Saved for Later",
  "Skipped",
  "Send Failed",
];

export function ApplicationsPage() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("all");

  const appsQuery = useQuery({
    queryKey: ["applications", filter],
    queryFn: () => api.getApplications(filter),
  });

  const statusMutation = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      api.updateApplicationStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Application Tracker</h1>
        <p className="text-sm text-slate-500">
          Full history of applications, Gmail message IDs, resume versions, and duplicate-company protection.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        {TRACKER_STATUSES.map((st) => (
          <button
            key={st}
            type="button"
            onClick={() => setFilter(st)}
            className={`rounded-full px-3 py-1 text-xs font-medium ${
              filter === st
                ? "bg-brand-600 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
            }`}
          >
            {st === "all" ? "All" : st}
          </button>
        ))}
      </div>

      {appsQuery.isLoading ? (
        <p className="text-sm text-slate-500">Loading applications...</p>
      ) : appsQuery.data && appsQuery.data.items.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <th className="px-4 py-3">Company / Role</th>
                <th className="px-4 py-3">Recipient</th>
                <th className="px-4 py-3">Resume</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Gmail Message ID</th>
                <th className="px-4 py-3">Sent Date</th>
                <th className="px-4 py-3">Update</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {appsQuery.data.items.map((app) => (
                <tr key={app.id}>
                  <td className="px-4 py-3">
                    <div className="font-semibold text-slate-900">{app.company_name}</div>
                    <div className="flex items-center gap-1 text-xs text-slate-500">
                      <span>{app.job_title}</span>
                      {app.job_url && (
                        <a
                          href={app.job_url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-brand-600 hover:underline"
                        >
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700">{app.recipient_email}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    {app.resume_version_name || "—"}
                  </td>
                  <td className="px-4 py-3">
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-800">
                      {app.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-500">
                    {app.gmail_message_id || "—"}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">
                    {app.sent_at ? new Date(app.sent_at).toLocaleString() : "—"}
                  </td>
                  <td className="px-4 py-3">
                    <select
                      aria-label={`Update status for ${app.company_name}`}
                      value=""
                      onChange={(e) => {
                        if (e.target.value) {
                          void statusMutation.mutateAsync({ id: app.id, status: e.target.value });
                        }
                      }}
                      className="rounded border border-slate-300 px-2 py-1 text-xs"
                    >
                      <option value="">Set status...</option>
                      <option value="Replied">Replied</option>
                      <option value="Interview Scheduled">Interview Scheduled</option>
                      <option value="Rejected">Rejected (Company)</option>
                      <option value="No Response">No Response</option>
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <ClipboardList className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-semibold text-slate-900">
            No applications in this status
          </h2>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
            Drafted, approved, and sent applications are tracked here with duplicate prevention.
          </p>
        </div>
      )}
    </div>
  );
}
