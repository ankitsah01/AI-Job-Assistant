import type {
  ApplicationItem,
  AuthUser,
  CandidateProfile,
  EmailTemplate,
  GmailMessageItem,
  GmailStatus,
  GmailSyncSummary,
  JobOpportunity,
  ListResponse,
  ManualLeadInput,
  OverviewMetrics,
  PdfLeadBatch,
  ResumeVersion,
} from "../types";

const API_BASE = "";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const isFormData = options.body instanceof FormData;
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(options.headers || {}),
    },
  });

  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: "Request failed" }));
    throw new Error(errorData.detail || `HTTP ${response.status}`);
  }

  return response.json() as Promise<T>;
}

export const api = {
  login: (email: string, password: string) =>
    request<AuthUser>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  logout: () =>
    request<{ authenticated: boolean }>("/api/auth/logout", {
      method: "POST",
    }),
  me: () => request<AuthUser>("/api/auth/me"),
  getOverview: () => request<OverviewMetrics>("/api/dashboard/overview"),
  getProfile: () => request<CandidateProfile>("/api/profile"),
  updateProfile: (
    profile: Omit<CandidateProfile, "id" | "primary_source_of_truth" | "updated_at">
  ) =>
    request<CandidateProfile>("/api/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    }),

  // Gmail
  getGmailStatus: () => request<GmailStatus>("/api/gmail/status"),
  getGmailConnectUrl: (includeSend = true) =>
    request<{ authorization_url: string }>(`/api/gmail/connect?include_send=${includeSend}`),
  disconnectGmail: () =>
    request<{ connected: boolean }>("/api/gmail/disconnect", { method: "POST" }),
  syncGmail: () =>
    request<GmailSyncSummary>("/api/gmail/sync", {
      method: "POST",
      body: JSON.stringify({ max_results: 25 }),
    }),
  getGmailMessages: (classification = "all") =>
    request<ListResponse<GmailMessageItem>>(
      `/api/gmail/messages?classification=${encodeURIComponent(classification)}`
    ),

  // Jobs
  getJobs: (statusFilter = "all", verification = "all") =>
    request<ListResponse<JobOpportunity>>(
      `/api/jobs?status=${encodeURIComponent(statusFilter)}&verification=${encodeURIComponent(verification)}`
    ),
  discoverJobs: (payload: {
    keywords: string[];
    location: string;
    sources: string[];
    greenhouse_boards: string[];
    lever_boards: string[];
    ashby_boards: string[];
  }) =>
    request<Record<string, number>>("/api/jobs/discover", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createManualJob: (payload: {
    company_name: string;
    job_title: string;
    description: string;
    location?: string;
    job_url: string;
    hr_email?: string;
  }) =>
    request<JobOpportunity>("/api/jobs/manual", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  promoteGmailJob: (gmailMessageId: number) =>
    request<JobOpportunity>(`/api/jobs/from-gmail/${gmailMessageId}`, { method: "POST" }),

  // AI
  analyzeJob: (jobId: number) =>
    request<JobOpportunity>(`/api/ai/jobs/${jobId}/analyze`, { method: "POST" }),
  draftEmail: (jobId: number, resumeId?: number) =>
    request<ApplicationItem>(`/api/ai/jobs/${jobId}/draft-email`, {
      method: "POST",
      body: JSON.stringify({ resume_id: resumeId ?? null }),
    }),

  // Resumes
  getResumes: () => request<ListResponse<ResumeVersion>>("/api/resumes"),
  uploadResume: (formData: FormData) =>
    request<ResumeVersion>("/api/resumes/upload", {
      method: "POST",
      body: formData,
    }),
  setDefaultResume: (resumeId: number) =>
    request<ResumeVersion>(`/api/resumes/${resumeId}/set-default`, { method: "POST" }),
  deleteResume: (resumeId: number) =>
    request<{ deleted: boolean }>(`/api/resumes/${resumeId}`, { method: "DELETE" }),

  // Applications & Approvals
  getApplications: (statusFilter = "all") =>
    request<ListResponse<ApplicationItem>>(
      `/api/applications?status=${encodeURIComponent(statusFilter)}`
    ),
  editApplication: (
    applicationId: number,
    payload: {
      recipient_email?: string;
      email_subject?: string;
      email_body?: string;
      resume_id?: number;
    }
  ) =>
    request<ApplicationItem>(`/api/applications/${applicationId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  approveAndSendApplication: (applicationId: number, idempotencyKey: string) =>
    request<ApplicationItem>(`/api/applications/${applicationId}/approve-and-send`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  rejectApplication: (applicationId: number) =>
    request<ApplicationItem>(`/api/applications/${applicationId}/reject`, { method: "POST" }),
  saveApplicationForLater: (applicationId: number) =>
    request<ApplicationItem>(`/api/applications/${applicationId}/save-for-later`, {
      method: "POST",
    }),
  updateApplicationStatus: (applicationId: number, status: string) =>
    request<ApplicationItem>(`/api/applications/${applicationId}/status`, {
      method: "POST",
      body: JSON.stringify({ status }),
    }),

  // Templates
  getTemplates: () => request<EmailTemplate[]>("/api/templates"),
  createTemplate: (payload: {
    name: string;
    category: string;
    subject_template: string;
    body_template: string;
    is_default: boolean;
  }) =>
    request<EmailTemplate>("/api/templates", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // PDF Lead Bulk Apply (Phase 1)
  getLeadBatches: () => request<ListResponse<PdfLeadBatch>>("/api/leads/batches"),
  uploadLeadPdf: (formData: FormData) =>
    request<PdfLeadBatch>("/api/leads/upload-pdf", {
      method: "POST",
      body: formData,
    }),
  submitManualLeads: (payload: {
    leads: ManualLeadInput[];
    auto_send: boolean;
    resume_id?: number | null;
  }) =>
    request<PdfLeadBatch>("/api/leads/submit-manual", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  sendSingleLeadItem: (itemId: number) =>
    request<PdfLeadBatch>(`/api/leads/items/${itemId}/send`, {
      method: "POST",
    }),
  skipSingleLeadItem: (itemId: number) =>
    request<PdfLeadBatch>(`/api/leads/items/${itemId}/skip`, {
      method: "POST",
    }),
  sendLeadBatchAll: (batchId: number) =>
    request<PdfLeadBatch>(`/api/leads/batches/${batchId}/send-all`, {
      method: "POST",
    }),
};
