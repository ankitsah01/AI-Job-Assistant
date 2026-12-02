import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Briefcase, ExternalLink, Plus, Search, Sparkles } from "lucide-react";
import { api } from "../services/api";

const VERIFICATION_BADGES: Record<string, string> = {
  Verified: "bg-emerald-50 text-emerald-700",
  "Public-unverified": "bg-amber-50 text-amber-800",
  Unknown: "bg-slate-100 text-slate-600",
};

export function JobsPage() {
  const queryClient = useQueryClient();
  const [keywords, setKeywords] = useState("Java, Spring Boot, Full Stack, Python");
  const [location, setLocation] = useState("Noida");
  const [greenhouseBoards, setGreenhouseBoards] = useState("");
  const [leverBoards, setLeverBoards] = useState("");
  const [showManual, setShowManual] = useState(false);
  const [manualForm, setManualForm] = useState({
    company_name: "",
    job_title: "",
    description: "",
    location: "Noida",
    job_url: "",
    hr_email: "",
  });
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const jobsQuery = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.getJobs(),
  });

  const discoverMutation = useMutation({
    mutationFn: api.discoverJobs,
    onSuccess: (res) => {
      setErrorMsg(null);
      setNotice(
        `Discovery complete: ${res.added} new jobs added, ${res.skipped_duplicates} duplicates skipped, ${res.verified_contacts} verified HR contacts.`
      );
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Discovery failed"),
  });

  const manualMutation = useMutation({
    mutationFn: api.createManualJob,
    onSuccess: (job) => {
      setErrorMsg(null);
      setNotice(`Added ${job.job_title} at ${job.company_name} (${job.contact_verification_status}).`);
      setShowManual(false);
      setManualForm({
        company_name: "",
        job_title: "",
        description: "",
        location: "Noida",
        job_url: "",
        hr_email: "",
      });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Failed to add job"),
  });

  const analyzeMutation = useMutation({
    mutationFn: api.analyzeJob,
    onSuccess: (job) => {
      setErrorMsg(null);
      setNotice(`AI match score for ${job.company_name}: ${job.relevance_score}/100.`);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "AI analysis failed"),
  });

  const draftMutation = useMutation({
    mutationFn: (jobId: number) => api.draftEmail(jobId),
    onSuccess: (app) => {
      setErrorMsg(null);
      setNotice(`Draft created for ${app.company_name}. Review in Pending Approvals.`);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Draft failed"),
  });

  const splitCsv = (val: string) =>
    val
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

  const handleDiscover = (e: FormEvent) => {
    e.preventDefault();
    void discoverMutation.mutateAsync({
      keywords: splitCsv(keywords),
      location,
      sources: ["remotive", "arbeitnow", "adzuna", "jooble", "jsearch"],
      greenhouse_boards: splitCsv(greenhouseBoards),
      lever_boards: splitCsv(leverBoards),
      ashby_boards: [],
    });
  };

  const handleManualSubmit = (e: FormEvent) => {
    e.preventDefault();
    void manualMutation.mutateAsync({
      ...manualForm,
      hr_email: manualForm.hr_email.trim() || undefined,
    });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Job Opportunities</h1>
          <p className="text-sm text-slate-500">
            Compliant discovery via public APIs & ATS boards (Greenhouse, Lever, Ashby) with MX contact verification.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowManual((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <Plus className="h-4 w-4" />
          Add Official Job
        </button>
      </div>

      <form
        onSubmit={handleDiscover}
        className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-4"
      >
        <div>
          <label className="block text-xs font-medium text-slate-600">Keywords</label>
          <input
            type="text"
            value={keywords}
            onChange={(e) => setKeywords(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">Location</label>
          <input
            type="text"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">
            Greenhouse / Lever Slugs (optional)
          </label>
          <input
            type="text"
            placeholder="e.g. razorpay,CRED"
            value={greenhouseBoards}
            onChange={(e) => {
              setGreenhouseBoards(e.target.value);
              setLeverBoards(e.target.value);
            }}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div className="flex items-end">
          <button
            type="submit"
            disabled={discoverMutation.isPending}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <Search className="h-4 w-4" />
            {discoverMutation.isPending ? "Searching..." : "Discover Real Jobs"}
          </button>
        </div>
      </form>

      {showManual && (
        <form
          onSubmit={handleManualSubmit}
          className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        >
          <h2 className="text-sm font-semibold text-slate-900">
            Add Job From Official Career Page
          </h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              placeholder="Company name"
              value={manualForm.company_name}
              onChange={(e) => setManualForm({ ...manualForm, company_name: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <input
              required
              placeholder="Job title (e.g. Java Backend Developer)"
              value={manualForm.job_title}
              onChange={(e) => setManualForm({ ...manualForm, job_title: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <input
              required
              type="url"
              placeholder="Official job URL"
              value={manualForm.job_url}
              onChange={(e) => setManualForm({ ...manualForm, job_url: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <input
              type="email"
              placeholder="Official HR email (leave empty if Apply via URL)"
              value={manualForm.hr_email}
              onChange={(e) => setManualForm({ ...manualForm, hr_email: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <textarea
            required
            rows={3}
            placeholder="Paste job description..."
            value={manualForm.description}
            onChange={(e) => setManualForm({ ...manualForm, description: e.target.value })}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={manualMutation.isPending}
            className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700"
          >
            Save Job Opportunity
          </button>
        </form>
      )}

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

      {jobsQuery.isLoading ? (
        <p className="text-sm text-slate-500">Loading job opportunities...</p>
      ) : jobsQuery.data && jobsQuery.data.items.length > 0 ? (
        <div className="space-y-3">
          {jobsQuery.data.items.map((job) => (
            <div
              key={job.id}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold text-slate-900">
                    {job.job_title} — <span className="text-slate-600">{job.company_name}</span>
                  </h3>
                  <p className="mt-1 text-xs text-slate-500">
                    Source: {job.source_type} | Location: {job.location || "Unspecified"} | Status:{" "}
                    <strong>{job.status}</strong>
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      VERIFICATION_BADGES[job.contact_verification_status] ||
                      VERIFICATION_BADGES.Unknown
                    }`}
                  >
                    {job.contact_verification_status}
                  </span>
                  {job.relevance_score !== null && job.relevance_score !== undefined && (
                    <span className="rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-semibold text-brand-700">
                      Match: {job.relevance_score}/100
                    </span>
                  )}
                </div>
              </div>

              {job.hr_email && (
                <p className="mt-2 text-xs text-slate-700">
                  HR Contact: <strong>{job.hr_email}</strong>
                </p>
              )}

              <p className="mt-2 line-clamp-2 text-xs text-slate-600">{job.description}</p>

              <div className="mt-4 flex flex-wrap items-center gap-2">
                <a
                  href={job.job_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  Open Posting
                </a>
                <button
                  type="button"
                  onClick={() => void analyzeMutation.mutateAsync(job.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-brand-200 bg-brand-50 px-3 py-1.5 text-xs font-medium text-brand-700 hover:bg-brand-100"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Analyze Fit
                </button>
                {job.contact_verification_status !== "Unknown" && job.hr_email && (
                  <button
                    type="button"
                    onClick={() => void draftMutation.mutateAsync(job.id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700"
                  >
                    Generate Draft for Approval
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <Briefcase className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-semibold text-slate-900">
            No job opportunities discovered yet
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-xs text-slate-500">
            Click &ldquo;Discover Real Jobs&rdquo; above to search Remotive, Arbeitnow, configured job APIs, or public Greenhouse/Lever ATS boards.
          </p>
        </div>
      )}
    </div>
  );
}
