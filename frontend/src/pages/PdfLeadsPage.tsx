import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ExternalLink, FileUp, Plus, Send, SkipForward, Sparkles, Trash2 } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../services/api";
import type { ManualLeadInput, PdfLeadItem } from "../types";

const OUTCOME_STYLES: Record<PdfLeadItem["outcome"], string> = {
  sent: "bg-emerald-50 text-emerald-700",
  drafted: "bg-brand-50 text-brand-700",
  apply_via_url: "bg-sky-50 text-sky-700",
  failed: "bg-red-50 text-red-700",
  invalid_email: "bg-amber-50 text-amber-800",
  not_eligible: "bg-amber-50 text-amber-800",
  skipped_duplicate: "bg-slate-100 text-slate-600",
  skipped_cooldown: "bg-slate-100 text-slate-600",
  skipped: "bg-slate-100 text-slate-600",
};

const EMPTY_ROW = (): ManualLeadInput => ({
  company_name: "",
  recruiter_name: "",
  hr_email: "",
  job_title: "",
  job_description: "",
  additional_instructions: "",
});

export function PdfLeadsPage() {
  const queryClient = useQueryClient();
  const [inputTab, setInputTab] = useState<"pdf" | "manual">("pdf");
  const [file, setFile] = useState<File | null>(null);
  const [manualRows, setManualRows] = useState<ManualLeadInput[]>([EMPTY_ROW()]);
  const [resumeId, setResumeId] = useState<string>("");
  const [autoSend, setAutoSend] = useState(false);

  const [expandedItemId, setExpandedItemId] = useState<number | null>(null);
  const [editingItemId, setEditingItemId] = useState<number | null>(null);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const resumesQuery = useQuery({
    queryKey: ["resumes"],
    queryFn: api.getResumes,
  });

  const batchesQuery = useQuery({
    queryKey: ["lead-batches"],
    queryFn: api.getLeadBatches,
  });

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["lead-batches"] });
    queryClient.invalidateQueries({ queryKey: ["applications"] });
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
  };

  const uploadMutation = useMutation({
    mutationFn: api.uploadLeadPdf,
    onSuccess: (batch) => {
      setErrorMsg(null);
      setFile(null);
      setNotice(
        `Processed "${batch.filename}": ${batch.total_extracted} matched leads analyzed, ${batch.drafts_created} email drafted, ${batch.sent_count} sent, ${batch.portal_count ?? 0} portal URL matches, ${batch.skipped_count} skipped/low-fit.`
      );
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to process PDF"),
  });

  const manualMutation = useMutation({
    mutationFn: api.submitManualLeads,
    onSuccess: (batch) => {
      setErrorMsg(null);
      setManualRows([EMPTY_ROW()]);
      setNotice(
        `Analyzed ${batch.total_extracted} company lead(s): ${batch.drafts_created} eligible drafted, ${batch.sent_count} sent, ${batch.skipped_count} skipped/not-eligible, ${batch.failed_count} failed.`
      );
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to analyze company leads"),
  });

  const sendSingleMutation = useMutation({
    mutationFn: api.sendSingleLeadItem,
    onSuccess: () => {
      setErrorMsg(null);
      setNotice("Application approved and sent via Gmail with resume attached.");
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to send application"),
  });

  const skipSingleMutation = useMutation({
    mutationFn: api.skipSingleLeadItem,
    onSuccess: () => {
      setErrorMsg(null);
      setNotice("Lead skipped.");
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to skip lead"),
  });

  const editDraftMutation = useMutation({
    mutationFn: ({
      applicationId,
      email_subject,
      email_body,
    }: {
      applicationId: number;
      email_subject: string;
      email_body: string;
    }) => api.editApplication(applicationId, { email_subject, email_body }),
    onSuccess: () => {
      setErrorMsg(null);
      setEditingItemId(null);
      setNotice("Email draft updated.");
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to save draft"),
  });

  const sendBatchMutation = useMutation({
    mutationFn: api.sendLeadBatchAll,
    onSuccess: (batch) => {
      setErrorMsg(null);
      setNotice(
        `Batch "${batch.filename}" send finished: ${batch.sent_count} sent, ${batch.failed_count} failed.`
      );
      invalidateAll();
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to send batch"),
  });

  const handlePdfSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!file) {
      setErrorMsg("Please choose a PDF file containing company/HR job details.");
      return;
    }
    const fd = new FormData();
    fd.append("file", file);
    fd.append("auto_send", String(autoSend));
    if (resumeId) {
      fd.append("resume_id", resumeId);
    }
    void uploadMutation.mutateAsync(fd);
  };

  const handleManualSubmit = (e: FormEvent) => {
    e.preventDefault();
    const validRows = manualRows.filter(
      (r) => r.company_name.trim() && r.hr_email.trim() && r.job_title.trim()
    );
    if (validRows.length === 0) {
      setErrorMsg("Enter at least one Company Name, HR Email, and Job Position.");
      return;
    }
    void manualMutation.mutateAsync({
      leads: validRows,
      auto_send: autoSend,
      resume_id: resumeId ? Number(resumeId) : null,
    });
  };

  const updateRow = (idx: number, field: keyof ManualLeadInput, value: string) => {
    setManualRows((prev) =>
      prev.map((row, i) => (i === idx ? { ...row, [field]: value } : row))
    );
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">PDF &amp; Direct Bulk Apply</h1>
        <p className="text-sm text-slate-500">
          Upload a multi-company PDF or enter company HR emails &amp; job descriptions directly. Gemini AI
          checks eligibility/approval fit against your resume, writes tailored emails for each company,
          and lets you apply one-by-one or send all eligible drafts.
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

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex gap-2 border-b border-slate-200 pb-3">
          <button
            type="button"
            onClick={() => setInputTab("pdf")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold ${
              inputTab === "pdf"
                ? "bg-brand-600 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            Upload Multi-Company PDF
          </button>
          <button
            type="button"
            onClick={() => setInputTab("manual")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold ${
              inputTab === "manual"
                ? "bg-brand-600 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            Enter Company Email &amp; JD Directly
          </button>
        </div>

        <div className="mb-4 grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-slate-700">
              Resume PDF Attachment
            </label>
            <select
              value={resumeId}
              onChange={(e) => setResumeId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-700"
            >
              <option value="">Use Default Resume</option>
              {resumesQuery.data?.items.map((r) => (
                <option key={r.id} value={String(r.id)}>
                  {r.version_name} ({r.original_filename}) {r.is_default ? "• Default" : ""}
                </option>
              ))}
            </select>
          </div>

          <label className="flex items-start gap-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={autoSend}
              onChange={(e) => setAutoSend(e.target.checked)}
              className="mt-0.5"
            />
            <span>
              <strong className="font-semibold text-slate-900">
                Auto-Send Eligible Leads Immediately
              </strong>
              <span className="block text-slate-500">
                Unchecked (Recommended): Review eligibility &amp; emails, then apply one-by-one.
                Checked: Auto-sends only eligible + MX-verified emails.
              </span>
            </span>
          </label>
        </div>

        {inputTab === "pdf" ? (
          <form onSubmit={handlePdfSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Job Leads PDF (max 5 MB — can contain multiple companies, HR emails &amp; JDs)
              </label>
              <input
                type="file"
                accept="application/pdf,.pdf"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="mt-1.5 block w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-brand-700"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={uploadMutation.isPending}
                className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
              >
                <FileUp className="h-4 w-4" />
                {uploadMutation.isPending
                  ? "Analyzing Fit & Drafting..."
                  : "Analyze PDF & Generate Emails"}
              </button>
              <Link to="/approvals" className="text-xs font-medium text-brand-700 hover:underline">
                Go to Pending Approvals →
              </Link>
            </div>
          </form>
        ) : (
          <form onSubmit={handleManualSubmit} className="space-y-4">
            {manualRows.map((row, idx) => (
              <div
                key={idx}
                className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-800">
                    Company #{idx + 1}
                  </span>
                  {manualRows.length > 1 && (
                    <button
                      type="button"
                      onClick={() =>
                        setManualRows((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="inline-flex items-center gap-1 text-xs text-red-600 hover:underline"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Remove
                    </button>
                  )}
                </div>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <input
                    required
                    placeholder="Company Name *"
                    value={row.company_name}
                    onChange={(e) => updateRow(idx, "company_name", e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  />
                  <input
                    required
                    type="email"
                    placeholder="HR / Recruiter Email *"
                    value={row.hr_email}
                    onChange={(e) => updateRow(idx, "hr_email", e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  />
                  <input
                    required
                    placeholder="Job Position *"
                    value={row.job_title}
                    onChange={(e) => updateRow(idx, "job_title", e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  />
                  <input
                    placeholder="HR / Recruiter Name (optional)"
                    value={row.recruiter_name || ""}
                    onChange={(e) => updateRow(idx, "recruiter_name", e.target.value)}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                  />
                </div>
                <textarea
                  rows={3}
                  placeholder="Paste Job Description / requirements (Gemini will analyze fit & eligibility and customize the email)..."
                  value={row.job_description}
                  onChange={(e) => updateRow(idx, "job_description", e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                />
                <input
                  placeholder="Extra instructions (optional, e.g. 'Highlight DRDO Java project')"
                  value={row.additional_instructions || ""}
                  onChange={(e) => updateRow(idx, "additional_instructions", e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
                />
              </div>
            ))}

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => setManualRows((prev) => [...prev, EMPTY_ROW()])}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Plus className="h-3.5 w-3.5" />
                Add Another Company
              </button>
              <button
                type="submit"
                disabled={manualMutation.isPending}
                className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
              >
                <Sparkles className="h-4 w-4" />
                {manualMutation.isPending
                  ? "Analyzing Eligibility & Drafting..."
                  : "Analyze Eligibility & Draft Emails"}
              </button>
            </div>
          </form>
        )}
      </div>

      <div className="space-y-4">
        <h2 className="text-base font-semibold text-slate-900">
          Analyzed Batches &amp; One-by-One Apply
        </h2>
        {batchesQuery.isLoading ? (
          <p className="text-sm text-slate-500">Loading batches...</p>
        ) : batchesQuery.data && batchesQuery.data.items.length > 0 ? (
          batchesQuery.data.items.map((batch) => (
            <div
              key={batch.id}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">{batch.filename}</h3>
                  <p className="text-xs text-slate-500">
                    Matched: {batch.total_extracted} • Email Drafted: {batch.drafts_created} • Sent:{" "}
                    {batch.sent_count} • Apply via Portal: {batch.portal_count ?? 0} • Skipped/Low-fit:{" "}
                    {batch.skipped_count} • Failed: {batch.failed_count}
                  </p>
                </div>
                {batch.drafts_created > 0 && (
                  <button
                    type="button"
                    disabled={sendBatchMutation.isPending}
                    onClick={() => void sendBatchMutation.mutateAsync(batch.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Approve &amp; Send All Eligible ({batch.drafts_created})
                  </button>
                )}
              </div>

              <div className="mt-3 space-y-3">
                {batch.items.map((item) => {
                  const isExpanded = expandedItemId === item.id;
                  const isEditing = editingItemId === item.id;
                  const canSendIndividually =
                    Boolean(item.application_id) &&
                    item.outcome !== "sent" &&
                    item.outcome !== "skipped" &&
                    item.outcome !== "skipped_duplicate" &&
                    item.outcome !== "skipped_cooldown" &&
                    item.outcome !== "invalid_email";

                  return (
                    <div
                      key={item.id}
                      className="rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-semibold text-slate-900">
                              {item.company_name}
                            </span>
                            <span className="text-slate-700">— {item.job_title}</span>
                            {item.relevance_score !== null && item.relevance_score !== undefined && (
                              <span
                                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold ${
                                  item.eligibility_status === "eligible"
                                    ? "bg-emerald-100 text-emerald-800"
                                    : "bg-amber-100 text-amber-800"
                                }`}
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                {item.eligibility_status === "eligible"
                                  ? `Eligible • ${item.relevance_score}/100`
                                  : `Low Fit • ${item.relevance_score}/100`}
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 text-slate-500">
                            {item.recruiter_name ? `HR: ${item.recruiter_name} • ` : ""}
                            {item.hr_email || (item.apply_url ? "Portal Application Link" : "No email")}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-medium ${
                              OUTCOME_STYLES[item.outcome] || "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {item.outcome}
                          </span>
                          {item.apply_url && (
                            <a
                              href={item.apply_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 rounded-md bg-sky-600 px-2.5 py-1 font-semibold text-white hover:bg-sky-700"
                            >
                              Apply on Portal
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          )}
                          {item.email_subject && (
                            <button
                              type="button"
                              onClick={() => setExpandedItemId(isExpanded ? null : item.id)}
                              className="font-medium text-brand-700 hover:underline"
                            >
                              {isExpanded ? "Hide Email" : "Preview / Edit"}
                            </button>
                          )}
                          {canSendIndividually && (
                            <>
                              <button
                                type="button"
                                disabled={sendSingleMutation.isPending}
                                onClick={() => void sendSingleMutation.mutateAsync(item.id)}
                                className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                              >
                                <Send className="h-3 w-3" />
                                {item.eligibility_status === "eligible"
                                  ? "Approve & Send"
                                  : "Send Anyway"}
                              </button>
                              <button
                                type="button"
                                disabled={skipSingleMutation.isPending}
                                onClick={() => void skipSingleMutation.mutateAsync(item.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2 py-1 font-medium text-slate-600 hover:bg-slate-100"
                              >
                                <SkipForward className="h-3 w-3" />
                                Skip
                              </button>
                            </>
                          )}
                        </div>
                      </div>

                      {item.eligibility_reason && (
                        <p className="mt-2 text-slate-600">
                          <strong>Fit Analysis:</strong> {item.eligibility_reason}
                        </p>
                      )}

                      {(item.matched_skills.length > 0 || item.missing_skills.length > 0) && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {item.matched_skills.map((s) => (
                            <span
                              key={`m-${s}`}
                              className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700"
                            >
                              ✓ {s}
                            </span>
                          ))}
                          {item.missing_skills.map((s) => (
                            <span
                              key={`x-${s}`}
                              className="rounded bg-amber-50 px-2 py-0.5 text-amber-800"
                            >
                              Missing: {s}
                            </span>
                          ))}
                        </div>
                      )}

                      {item.detail && <p className="mt-1.5 text-slate-600">{item.detail}</p>}

                      {isExpanded && item.email_subject && item.application_id && (
                        <div className="mt-3 rounded border border-slate-200 bg-white p-3">
                          {isEditing ? (
                            <div className="space-y-2">
                              <input
                                value={editSubject}
                                onChange={(e) => setEditSubject(e.target.value)}
                                className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
                              />
                              <textarea
                                rows={7}
                                value={editBody}
                                onChange={(e) => setEditBody(e.target.value)}
                                className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs"
                              />
                              <div className="flex gap-2">
                                <button
                                  type="button"
                                  disabled={editDraftMutation.isPending}
                                  onClick={() =>
                                    void editDraftMutation.mutateAsync({
                                      applicationId: item.application_id!,
                                      email_subject: editSubject,
                                      email_body: editBody,
                                    })
                                  }
                                  className="rounded bg-brand-600 px-3 py-1 font-semibold text-white hover:bg-brand-700"
                                >
                                  Save Draft
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setEditingItemId(null)}
                                  className="rounded border border-slate-300 px-3 py-1 text-slate-600"
                                >
                                  Cancel
                                </button>
                              </div>
                            </div>
                          ) : (
                            <>
                              <div className="flex items-center justify-between gap-2">
                                <p className="font-semibold text-slate-800">
                                  Subject: {item.email_subject}
                                </p>
                                {item.outcome !== "sent" && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingItemId(item.id);
                                      setEditSubject(item.email_subject || "");
                                      setEditBody(item.email_body || "");
                                    }}
                                    className="font-medium text-brand-700 hover:underline"
                                  >
                                    Edit Email
                                  </button>
                                )}
                              </div>
                              <pre className="mt-2 whitespace-pre-wrap font-sans text-xs text-slate-700">
                                {item.email_body}
                              </pre>
                            </>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))
        ) : (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-brand-50 text-brand-600">
              <Sparkles className="h-5 w-5" />
            </div>
            <p className="mt-2 text-sm font-medium text-slate-900">No batches analyzed yet</p>
            <p className="mt-1 text-xs text-slate-500">
              Upload a multi-company PDF or enter company HR details above to analyze eligibility and
              apply one-by-one.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
