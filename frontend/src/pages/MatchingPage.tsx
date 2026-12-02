import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useState } from "react";
import { api } from "../services/api";

export function MatchingPage() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const jobsQuery = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.getJobs(),
  });

  const draftMutation = useMutation({
    mutationFn: (jobId: number) => api.draftEmail(jobId),
    onSuccess: (app) => {
      setErrorMsg(null);
      setNotice(`Draft generated for ${app.company_name}. Review in Pending Approvals.`);
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to draft email"),
  });

  const analyzedJobs = (jobsQuery.data?.items || []).filter(
    (j) => j.relevance_score !== null && j.relevance_score !== undefined
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">AI Job Matching</h1>
        <p className="text-sm text-slate-500">
          Gemini AI fit analysis comparing each job against your resume and profile without inventing qualifications.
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

      {analyzedJobs.length > 0 ? (
        <div className="space-y-4">
          {analyzedJobs.map((job) => (
            <div key={job.id} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    {job.job_title} — {job.company_name}
                  </h2>
                  <p className="text-xs text-slate-500">
                    {job.experience_compatibility} • {job.location_compatibility}
                  </p>
                </div>
                <span className="rounded-full bg-brand-50 px-3 py-1 text-sm font-bold text-brand-700">
                  {job.relevance_score}/100
                </span>
              </div>

              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div>
                  <p className="text-xs font-medium text-emerald-700">Matched Skills</p>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {job.matched_skills.map((s) => (
                      <span
                        key={s}
                        className="rounded bg-emerald-50 px-2 py-0.5 text-xs text-emerald-700"
                      >
                        {s}
                      </span>
                    ))}
                  </div>
                </div>
                <div>
                  <p className="text-xs font-medium text-amber-700">Missing Skills</p>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {job.missing_skills.length > 0 ? (
                      job.missing_skills.map((s) => (
                        <span
                          key={s}
                          className="rounded bg-amber-50 px-2 py-0.5 text-xs text-amber-700"
                        >
                          {s}
                        </span>
                      ))
                    ) : (
                      <span className="text-xs text-slate-500">None</span>
                    )}
                  </div>
                </div>
              </div>

              {job.ai_recommendation && (
                <p className="mt-3 text-xs text-slate-600">{job.ai_recommendation}</p>
              )}

              {job.hr_email && job.contact_verification_status !== "Unknown" && (
                <button
                  type="button"
                  onClick={() => void draftMutation.mutateAsync(job.id)}
                  className="mt-4 rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                >
                  Draft Personalized Email
                </button>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <Sparkles className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-semibold text-slate-900">No jobs analyzed yet</h2>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
            Go to Job Opportunities and click &ldquo;Analyze Fit&rdquo; on any discovered job (requires GEMINI_API_KEY in .env).
          </p>
        </div>
      )}
    </div>
  );
}
