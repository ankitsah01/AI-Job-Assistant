import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Briefcase, Link2, Mail, RefreshCw, ShieldCheck, Unlink } from "lucide-react";
import { api } from "../services/api";

const CLASSIFICATION_TABS = [
  { key: "all", label: "All" },
  { key: "recruiter_invite", label: "Recruiter Invites" },
  { key: "interview_invite", label: "Interviews" },
  { key: "job_alert", label: "Job Alerts" },
  { key: "reply", label: "Replies" },
  { key: "rejection", label: "Rejections" },
  { key: "other", label: "Other" },
];

const BADGE_CLASSES: Record<string, string> = {
  interview_invite: "bg-emerald-50 text-emerald-700",
  recruiter_invite: "bg-brand-50 text-brand-700",
  reply: "bg-sky-50 text-sky-700",
  job_alert: "bg-amber-50 text-amber-700",
  rejection: "bg-rose-50 text-rose-700",
  other: "bg-slate-100 text-slate-600",
};

export function GmailInboxPage() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("all");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const statusQuery = useQuery({
    queryKey: ["gmail", "status"],
    queryFn: api.getGmailStatus,
  });

  const messagesQuery = useQuery({
    queryKey: ["gmail", "messages", filter],
    queryFn: () => api.getGmailMessages(filter),
  });

  const syncMutation = useMutation({
    mutationFn: api.syncGmail,
    onSuccess: (summary) => {
      setErrorMsg(null);
      setNotice(
        `Synced ${summary.account_email}: ${summary.new_messages} new messages, ${summary.skipped_duplicates} duplicates skipped.`
      );
      queryClient.invalidateQueries({ queryKey: ["gmail"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
  });

  const promoteMutation = useMutation({
    mutationFn: api.promoteGmailJob,
    onSuccess: (job) => {
      setErrorMsg(null);
      setNotice(`Added job opportunity: ${job.job_title} at ${job.company_name}.`);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "Could not promote email to job.");
    },
  });

  const disconnectMutation = useMutation({
    mutationFn: api.disconnectGmail,
    onSuccess: () => {
      setNotice("Gmail disconnected.");
      queryClient.invalidateQueries({ queryKey: ["gmail"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
  });

  const handleConnect = async () => {
    setErrorMsg(null);
    try {
      const res = await api.getGmailConnectUrl(true);
      window.location.href = res.authorization_url;
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start Gmail OAuth.");
    }
  };

  const status = statusQuery.data;
  const hasSendScope = Boolean(
    status?.scopes.some((s) => s.includes("gmail.send"))
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Gmail Inbox</h1>
          <p className="text-sm text-slate-500">
            OAuth 2.0 inbox scanning (`gmail.readonly`) and approval-gated sending (`gmail.send`).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {status?.connected ? (
            <>
              {!hasSendScope && (
                <button
                  type="button"
                  onClick={() => void handleConnect()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                >
                  <Link2 className="h-3.5 w-3.5" />
                  Upgrade OAuth for Send
                </button>
              )}
              <button
                type="button"
                onClick={() => void syncMutation.mutateAsync()}
                disabled={syncMutation.isPending}
                className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
              >
                <RefreshCw
                  className={`h-4 w-4 ${syncMutation.isPending ? "animate-spin" : ""}`}
                />
                {syncMutation.isPending ? "Syncing..." : "Sync Inbox"}
              </button>
              <button
                type="button"
                onClick={() => void disconnectMutation.mutateAsync()}
                disabled={disconnectMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                <Unlink className="h-4 w-4" />
                Disconnect
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => void handleConnect()}
              className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700"
            >
              <Link2 className="h-4 w-4" />
              Connect Gmail (Read + Send)
            </button>
          )}
        </div>
      </div>

      {status && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 text-sm">
          <ShieldCheck
            className={`h-5 w-5 ${status.connected ? "text-emerald-600" : "text-slate-400"}`}
          />
          {status.connected ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-slate-900">
                Connected as {status.account_email}
              </span>
              <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                Scopes: {status.scopes.join(", ")}
              </span>
            </div>
          ) : (
            <span className="text-slate-600">
              {status.oauth_configured
                ? "Google OAuth credentials detected. Click Connect Gmail to authorize inbox scanning and approval-gated sending."
                : "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env (see README) to connect your Gmail account."}
            </span>
          )}
        </div>
      )}

      {(errorMsg || syncMutation.error) && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {errorMsg ||
            (syncMutation.error instanceof Error ? syncMutation.error.message : "Sync failed")}
        </div>
      )}

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
          {notice}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {CLASSIFICATION_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setFilter(tab.key)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors ${
              filter === tab.key
                ? "bg-brand-600 text-white"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {messagesQuery.isLoading ? (
        <p className="text-sm text-slate-500">Loading Gmail messages...</p>
      ) : messagesQuery.data && messagesQuery.data.items.length > 0 ? (
        <div className="space-y-3">
          {messagesQuery.data.items.map((msg) => (
            <div
              key={msg.id}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">{msg.subject}</h3>
                  <p className="mt-0.5 text-xs text-slate-500">From: {msg.sender}</p>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      BADGE_CLASSES[msg.classification] || BADGE_CLASSES.other
                    }`}
                  >
                    {msg.classification}
                  </span>
                  {(msg.classification === "recruiter_invite" ||
                    msg.classification === "interview_invite") && (
                    <button
                      type="button"
                      onClick={() => void promoteMutation.mutateAsync(msg.id)}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <Briefcase className="h-3.5 w-3.5" />
                      Add to Jobs
                    </button>
                  )}
                </div>
              </div>

              {(msg.extracted_company || msg.extracted_role || msg.extracted_hr_email) && (
                <div className="mt-3 flex flex-wrap gap-3 text-xs text-slate-600">
                  {msg.extracted_company && (
                    <span>
                      Company: <strong className="text-slate-800">{msg.extracted_company}</strong>
                    </span>
                  )}
                  {msg.extracted_role && (
                    <span>
                      Role: <strong className="text-slate-800">{msg.extracted_role}</strong>
                    </span>
                  )}
                  {msg.extracted_hr_email && (
                    <span>
                      Contact:{" "}
                      <strong className="text-slate-800">{msg.extracted_hr_email}</strong>
                    </span>
                  )}
                </div>
              )}

              {msg.snippet && (
                <p className="mt-2 line-clamp-2 text-xs text-slate-600">{msg.snippet}</p>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <Mail className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-semibold text-slate-900">
            No scanned messages in this view
          </h2>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
            Connect your Gmail account via OAuth and click Sync Inbox to classify recruiter invites, interviews, and job alerts.
          </p>
        </div>
      )}
    </div>
  );
}
