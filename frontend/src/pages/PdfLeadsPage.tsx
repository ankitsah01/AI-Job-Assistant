import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileUp, Send, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../services/api";
import type { PdfLeadItem } from "../types";

const OUTCOME_STYLES: Record<PdfLeadItem["outcome"], string> = {
  sent: "bg-emerald-50 text-emerald-700",
  drafted: "bg-brand-50 text-brand-700",
  failed: "bg-red-50 text-red-700",
  invalid_email: "bg-amber-50 text-amber-800",
  skipped_duplicate: "bg-slate-100 text-slate-600",
  skipped_cooldown: "bg-slate-100 text-slate-600",
};

export function PdfLeadsPage() {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [resumeId, setResumeId] = useState<string>("");
  const [autoSend, setAutoSend] = useState(false);
  const [expandedItemId, setExpandedItemId] = useState<number | null>(null);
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

  const uploadMutation = useMutation({
    mutationFn: api.uploadLeadPdf,
    onSuccess: (batch) => {
      setErrorMsg(null);
      setFile(null);
      setNotice(
        `Processed "${batch.filename}": ${batch.total_extracted} leads extracted, ${batch.drafts_created} drafted, ${batch.sent_count} sent, ${batch.skipped_count} skipped, ${batch.failed_count} failed.`
      );
      queryClient.invalidateQueries({ queryKey: ["lead-batches"] });
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to process PDF"),
  });

  const sendBatchMutation = useMutation({
    mutationFn: api.sendLeadBatchAll,
    onSuccess: (batch) => {
      setErrorMsg(null);
      setNotice(
        `Batch "${batch.filename}" send finished: ${batch.sent_count} sent, ${batch.failed_count} failed.`
      );
      queryClient.invalidateQueries({ queryKey: ["lead-batches"] });
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to send batch"),
  });

  const handleSubmit = (e: FormEvent) => {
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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">PDF Bulk Apply</h1>
        <p className="text-sm text-slate-500">
          Upload a PDF of companies, HR contacts, and roles. Gemini AI extracts every lead, verifies HR
          emails, writes personalized applications grounded in your resume, and attaches your PDF resume.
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

      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-slate-700">
              Job Leads PDF (max 5 MB)
            </label>
            <input
              type="file"
              accept="application/pdf,.pdf"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="mt-1.5 block w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-3 file:py-1 file:text-xs file:font-semibold file:text-brand-700"
            />
          </div>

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
              Auto-Send Verified Emails Immediately
            </strong>
            <span className="block text-slate-500">
              Unchecked (Recommended): Drafts are queued in Pending Approvals so you can preview or
              Approve &amp; Send All. Checked: MX-verified emails send immediately via connected Gmail
              within your daily limit.
            </span>
          </span>
        </label>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            disabled={uploadMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <FileUp className="h-4 w-4" />
            {uploadMutation.isPending ? "Extracting & Drafting..." : "Process Leads PDF"}
          </button>
          <Link
            to="/approvals"
            className="text-xs font-medium text-brand-700 hover:underline"
          >
            Go to Pending Approvals →
          </Link>
        </div>
      </form>

      <div className="space-y-4">
        <h2 className="text-base font-semibold text-slate-900">Processed PDF Batches</h2>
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
                    Extracted: {batch.total_extracted} • Drafted: {batch.drafts_created} • Sent:{" "}
                    {batch.sent_count} • Skipped: {batch.skipped_count} • Failed:{" "}
                    {batch.failed_count}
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
                    Approve &amp; Send Pending ({batch.drafts_created})
                  </button>
                )}
              </div>

              <div className="mt-3 space-y-2">
                {batch.items.map((item) => {
                  const isExpanded = expandedItemId === item.id;
                  return (
                    <div
                      key={item.id}
                      className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <span className="font-semibold text-slate-900">
                            {item.company_name}
                          </span>{" "}
                          — <span className="text-slate-700">{item.job_title}</span>
                          {item.recruiter_name && (
                            <span className="text-slate-500"> • HR: {item.recruiter_name}</span>
                          )}
                          {item.hr_email && (
                            <span className="text-slate-500"> • {item.hr_email}</span>
                          )}
                        </div>
                        <div className="flex items-center gap-2">
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-medium ${
                              OUTCOME_STYLES[item.outcome] || "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {item.outcome}
                          </span>
                          {item.email_subject && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedItemId(isExpanded ? null : item.id)
                              }
                              className="font-medium text-brand-700 hover:underline"
                            >
                              {isExpanded ? "Hide Email" : "Preview Email"}
                            </button>
                          )}
                        </div>
                      </div>
                      {item.detail && (
                        <p className="mt-1 text-slate-600">{item.detail}</p>
                      )}
                      {isExpanded && item.email_subject && (
                        <div className="mt-2 rounded border border-slate-200 bg-white p-3">
                          <p className="font-semibold text-slate-800">
                            Subject: {item.email_subject}
                          </p>
                          <pre className="mt-2 whitespace-pre-wrap font-sans text-xs text-slate-700">
                            {item.email_body}
                          </pre>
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
            <p className="mt-2 text-sm font-medium text-slate-900">No PDF lead batches yet</p>
            <p className="mt-1 text-xs text-slate-500">
              Upload a PDF containing company names, HR emails, and job roles above.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
