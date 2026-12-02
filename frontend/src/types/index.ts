export interface AuthUser {
  email: string;
  authenticated: boolean;
}

export interface ExperienceItem {
  organization: string;
  role: string;
  duration: string;
  highlights: string[];
}

export interface ProjectItem {
  name: string;
  description: string;
  url?: string | null;
}

export interface CandidateProfile {
  id: number;
  full_name: string;
  email: string;
  phone: string;
  location: string;
  education: string;
  experience: ExperienceItem[];
  projects: ProjectItem[];
  skills: string[];
  github_url?: string | null;
  portfolio_url?: string | null;
  linkedin_url?: string | null;
  target_roles: string[];
  preferred_locations: string[];
  experience_preference: string;
  min_salary_inr: number;
  max_salary_inr: number;
  salary_negotiable: boolean;
  work_modes: string[];
  daily_send_limit: number;
  company_cooldown_days: number;
  primary_source_of_truth: string;
  updated_at: string;
}

export interface AuditLog {
  id: number;
  actor: string;
  action: string;
  entity_type: string;
  entity_id?: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface OverviewMetrics {
  total_jobs_discovered: number;
  relevant_jobs: number;
  pending_approvals: number;
  applications_sent: number;
  interview_invitations: number;
  response_rate: number;
  sent_today: number;
  daily_send_limit: number;
  gmail_connected: boolean;
  gmail_send_enabled: boolean;
  recent_audit_logs: AuditLog[];
}

export interface EmailTemplate {
  id: number;
  name: string;
  category: string;
  subject_template: string;
  body_template: string;
  is_default: boolean;
  updated_at: string;
}

export interface GmailStatus {
  connected: boolean;
  oauth_configured: boolean;
  account_email?: string | null;
  scopes: string[];
  total_messages: number;
  gmail_send_enabled: boolean;
}

export interface GmailMessageItem {
  id: number;
  gmail_message_id: string;
  gmail_thread_id?: string | null;
  sender: string;
  subject: string;
  snippet?: string | null;
  body_preview?: string | null;
  classification: string;
  extracted_company?: string | null;
  extracted_role?: string | null;
  extracted_hr_email?: string | null;
  received_at?: string | null;
  processed_at: string;
}

export interface GmailSyncSummary {
  account_email: string;
  new_messages: number;
  skipped_duplicates: number;
  classifications: Record<string, number>;
}

export interface JobOpportunity {
  id: number;
  company_name: string;
  job_title: string;
  description: string;
  required_skills: string[];
  experience_requirement?: string | null;
  location?: string | null;
  work_mode?: string | null;
  salary_text?: string | null;
  job_url: string;
  source_type: string;
  hr_email?: string | null;
  contact_source?: string | null;
  contact_verification_status: "Verified" | "Public-unverified" | "Unknown";
  mx_valid?: boolean | null;
  status: string;
  relevance_score?: number | null;
  matched_skills: string[];
  missing_skills: string[];
  experience_compatibility?: string | null;
  location_compatibility?: string | null;
  ai_recommendation?: string | null;
  discovered_at: string;
}

export interface ResumeVersion {
  id: number;
  version_name: string;
  category: string;
  original_filename: string;
  stored_filename: string;
  file_size_bytes: number;
  sha256_hash: string;
  is_default: boolean;
  extracted_text?: string | null;
  extracted_skills: string[];
  created_at: string;
}

export interface ApplicationItem {
  id: number;
  job_id: number;
  company_name: string;
  job_title: string;
  recipient_email: string;
  contact_verification_status: string;
  email_subject: string;
  email_body: string;
  resume_id?: number | null;
  resume_version_name?: string | null;
  resume_filename?: string | null;
  status: string;
  approval_hash?: string | null;
  approved_at?: string | null;
  gmail_message_id?: string | null;
  gmail_thread_id?: string | null;
  sent_at?: string | null;
  last_error?: string | null;
  job_description: string;
  job_url: string;
  relevance_score?: number | null;
  created_at: string;
  updated_at: string;
}

export interface ListResponse<T> {
  items: T[];
  total: number;
}

export interface PdfLeadItem {
  id: number;
  batch_id: number;
  company_name: string;
  recruiter_name?: string | null;
  hr_email?: string | null;
  apply_url?: string | null;
  job_title: string;
  job_description?: string;
  additional_instructions?: string | null;
  job_id?: number | null;
  application_id?: number | null;
  relevance_score?: number | null;
  matched_skills: string[];
  missing_skills: string[];
  eligibility_status: string;
  eligibility_reason?: string | null;
  outcome:
    | "drafted"
    | "sent"
    | "failed"
    | "invalid_email"
    | "skipped_duplicate"
    | "skipped_cooldown"
    | "not_eligible"
    | "apply_via_url"
    | "skipped";
  detail?: string | null;
  email_subject?: string | null;
  email_body?: string | null;
  application_status?: string | null;
  created_at: string;
}

export interface ManualLeadInput {
  company_name: string;
  recruiter_name?: string;
  hr_email: string;
  job_title: string;
  job_description: string;
  additional_instructions?: string;
}

export interface PdfLeadBatch {
  id: number;
  filename: string;
  mode: "review" | "auto_send";
  resume_id?: number | null;
  total_extracted: number;
  drafts_created: number;
  sent_count: number;
  portal_count?: number;
  failed_count: number;
  skipped_count: number;
  status: string;
  created_at: string;
  items: PdfLeadItem[];
}
