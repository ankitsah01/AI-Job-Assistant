import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, CheckCircle2, Edit3, Paperclip, Send, XCircle } from "lucide-react";
import { api } from "../services/api";
import type { ApplicationItem } from "../types";

export function ApprovalsPage() {
  const queryClient = useQueryClient();
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState<{
    recipient_email: string;
    email_subject: string;
    email_body: string;
    resume_id: number | "";
  }>({ recipient_email: "", email_subject: "", email_body: "", resume_id: "" });
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const appsQuery = useQuery({
    queryKey: ["applications", "Pending Approval"],
    queryFn: () => api.getApplications("Pending Approval"),
  });

  const savedQuery = useQuery({
    queryKey: ["applications", "Saved for Later"],
    queryFn: () => api.getApplications("Saved for Later"),
  });

  const resumesQuery = useQuery({
    queryKey: ["resumes"],
    queryFn: api.getResumes,
  });

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["applications"] });
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
  };

  const approveSendMutation = useMutation({
    mutationFn: (id: number) =>
      api.approveAndSendApplication(id, `ui-${id}-${Date.now()}-${Math.random().toString(36).slice(2)}`),
    onSuccess: (app) => {
      setErrorMsg(null);
      setNotice(`Approved and sent to ${app.recipient_email} (Gmail ID: ${app.gmail_message_id}).`);
      invalidateAll();
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "Approve & Send failed");
      invalidateAll();
    },
  });

  const editMutation = useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: number;
      payload: {
        recipient_email?: string;
        email_subject?: string;
        email_body?: string;
        resume_id?: number;
      };
    }) => api.editApplication(id, payload),
    onSuccess: () => {
      setErrorMsg(null);
      setNotice("Draft updated. Prior approval hash cleared for review.");
      setEditingId(null);
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to save edit"),
  });

  const rejectMutation = useMutation({
    mutationFn: api.rejectApplication,
    onSuccess: (app) => {
      setErrorMsg(null);
      setNotice(`Rejected draft for ${app.company_name} (${app.status}).`);
      invalidateAll();
    },
  });

  const saveLaterMutation = useMutation({
    mutationFn: api.saveApplicationForLater,
    onSuccess: (app) => {
      setErrorMsg(null);
      setNotice(`Saved ${app.company_name} for later.`);
      invalidateAll();
    },
  });

  const startEdit = (app: ApplicationItem) => {
    setEditingId(app.id);
    setEditForm({
      recipient_email: app.recipient_email,
      email_subject: app.email_subject,
      email_body: app.email_body,
      resume_id: app.resume_id ?? "",
    });
  };

  const pendingItems = [
    ...(appsQuery.data?.items || []),
    ...(savedQuery.data?.items || []),
  ];
  const resumes = resumesQuery.data?.items || [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Pending Approvals</h1>
        <p className="text-sm text-slate-500">
          Mandatory human-in-the-loop gate. No email is ever sent unless you click &ldquo;Approve &amp; Send&rdquo;.
        </p>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          {errorMsg}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
          {notice}
        </div>
      )}

      {appsQuery.isLoading ? (
        <p className="text-sm text-slate-500">Loading pending approvals...</p>
      ) : pendingItems.length > 0 ? (
        <div className="space-y-5">
          {pendingItems.map((app) => {
            const isEditing = editingId === app.id;
            return (
              <div
                key={app.id}
                className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
                  <div>
                    <h2 className="text-lg font-semibold text-slate-900">
                      {app.job_title} — <span className="text-slate-600">{app.company_name}</span>
                    </h2>
                    <p className="mt-1 text-xs text-slate-600">
                      HR Email: <strong>{app.recipient_email}</strong> • Verification:{" "}
                      <span
                        className={`rounded-full px-2 py-0.5 font-medium ${
                          app.contact_verification_status === "Verified"
                            ? "bg-emerald-50 text-emerald-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {app.contact_verification_status}
                      </span>
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    {app.relevance_score !== null && app.relevance_score !== undefined && (
                      <span className="rounded-full bg-brand-50 px-3 py-1 text-xs font-semibold text-brand-700">
                        Match: {app.relevance_score}/100
                      </span>
                    )}
                    <span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800">
                      {app.status}
                    </span>
                  </div>
                </div>

                {app.job_description && (
                  <details className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                    <summary className="cursor-pointer font-medium text-slate-700">
                      View Job Description
                    </summary>
                    <p className="mt-2 whitespace-pre-wrap">{app.job_description}</p>
                  </details>
                )}

                {isEditing ? (
                  <div className="mt-4 space-y-3">
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="block text-xs font-medium text-slate-600">
                          Recipient Email
                        </label>
                        <input
                          type="email"
                          value={editForm.recipient_email}
                          onChange={(e) =>
                            setEditForm({ ...editForm, recipient_email: e.target.value })
                          }
                          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-slate-600">
                          Attached Resume PDF
                        </label>
                        <select
                          value={editForm.resume_id}
                          onChange={(e) =>
                            setEditForm({
                              ...editForm,
                              resume_id: e.target.value ? Number(e.target.value) : "",
                            })
                          }
                          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                        >
                          <option value="">-- Select PDF Resume --</option>
                          {resumes.map((r) => (
                            <option key={r.id} value={r.id}>
                              {r.version_name} ({r.original_filename})
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-600">Subject</label>
                      <input
                        type="text"
                        value={editForm.email_subject}
                        onChange={(e) =>
                          setEditForm({ ...editForm, email_subject: e.target.value })
                        }
                        className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-600">Body</label>
                      <textarea
                        rows={8}
                        value={editForm.email_body}
                        onChange={(e) =>
                          setEditForm({ ...editForm, email_body: e.target.value })
                        }
                        className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                      />
                    </div>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          void editMutation.mutateAsync({
                            id: app.id,
                            payload: {
                              recipient_email: editForm.recipient_email,
                              email_subject: editForm.email_subject,
                              email_body: editForm.email_body,
                              resume_id:
                                editForm.resume_id === "" ? undefined : Number(editForm.resume_id),
                            },
                          })
                        }
                        className="rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700"
                      >
                        Save Changes
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-4 space-y-3">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                      <p className="text-xs font-semibold text-slate-800">
                        Subject: {app.email_subject}
                      </p>
                      <pre className="mt-2 whitespace-pre-wrap font-sans text-sm text-slate-700">
                        {app.email_body}
                      </pre>
                    </div>

                    <div className="flex items-center gap-2 text-xs text-slate-600">
                      <Paperclip className="h-3.5 w-3.5" />
                      <span>
                        Attachment:{" "}
                        <strong>
                          {app.resume_filename
                            ? `${app.resume_version_name} (${app.resume_filename})`
                            : "No PDF resume selected (upload in Resume Manager or Edit Email)"}
                        </strong>
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 pt-2">
                      <button
                        type="button"
                        onClick={() => void approveSendMutation.mutateAsync(app.id)}
                        disabled={approveSendMutation.isPending}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                      >
                        <Send className="h-3.5 w-3.5" />
                        Approve &amp; Send
                      </button>
                      <button
                        type="button"
                        onClick={() => startEdit(app)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                        Edit Email
                      </button>
                      <button
                        type="button"
                        onClick={() => void saveLaterMutation.mutateAsync(app.id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Bookmark className="h-3.5 w-3.5" />
                        Save for Later
                      </button>
                      <button
                        type="button"
                        onClick={() => void rejectMutation.mutateAsync(app.id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-medium text-red-700 hover:bg-red-100"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <CheckCircle2 className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-semibold text-slate-900">
            No pending applications awaiting approval
          </h2>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
            Generate a personalized email draft from Job Opportunities or AI Job Matching to review and approve it here.
          </p>
        </div>
      )}
    </div>
  );
}
