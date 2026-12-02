import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save } from "lucide-react";
import { api } from "../services/api";
import type { CandidateProfile } from "../types";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { data: profile, isLoading } = useQuery({
    queryKey: ["profile"],
    queryFn: api.getProfile,
  });

  const [form, setForm] = useState<CandidateProfile | null>(null);
  const [skillsText, setSkillsText] = useState("");
  const [rolesText, setRolesText] = useState("");
  const [locationsText, setLocationsText] = useState("");
  const [workModesText, setWorkModesText] = useState("");
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    if (profile) {
      setForm(profile);
      setSkillsText(profile.skills.join(", "));
      setRolesText(profile.target_roles.join(", "));
      setLocationsText(profile.preferred_locations.join(", "));
      setWorkModesText(profile.work_modes.join(", "));
    }
  }, [profile]);

  const mutation = useMutation({
    mutationFn: api.updateProfile,
    onSuccess: (updated) => {
      queryClient.setQueryData(["profile"], updated);
      queryClient.invalidateQueries({ queryKey: ["dashboard", "overview"] });
      setSavedNotice("Profile and safety settings saved.");
    },
  });

  if (isLoading || !form) {
    return <p className="text-sm text-slate-500">Loading candidate profile...</p>;
  }

  const parseCsv = (text: string) =>
    text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSavedNotice(null);
    await mutation.mutateAsync({
      full_name: form.full_name,
      email: form.email,
      phone: form.phone,
      location: form.location,
      education: form.education,
      experience: form.experience,
      projects: form.projects,
      skills: parseCsv(skillsText),
      github_url: form.github_url || null,
      portfolio_url: form.portfolio_url || null,
      linkedin_url: form.linkedin_url || null,
      target_roles: parseCsv(rolesText),
      preferred_locations: parseCsv(locationsText),
      experience_preference: form.experience_preference,
      min_salary_inr: Number(form.min_salary_inr),
      max_salary_inr: Number(form.max_salary_inr),
      salary_negotiable: form.salary_negotiable,
      work_modes: parseCsv(workModesText),
      daily_send_limit: Number(form.daily_send_limit),
      company_cooldown_days: Number(form.company_cooldown_days),
    });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Settings & Candidate Profile</h1>
        <p className="text-sm text-slate-500">
          Editable initial profile data. Once you upload a PDF resume in Phase 5, your default resume becomes the primary source of truth.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">Personal & Contact Details</h2>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-600">Full Name</label>
              <input
                type="text"
                value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">Email</label>
              <input
                type="email"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">Phone</label>
              <input
                type="text"
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">Location</label>
              <input
                type="text"
                value={form.location}
                onChange={(e) => setForm({ ...form, location: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-xs font-medium text-slate-600">Education</label>
              <input
                type="text"
                value={form.education}
                onChange={(e) => setForm({ ...form, education: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">Links & Signature URLs</h2>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-medium text-slate-600">GitHub URL</label>
              <input
                type="url"
                value={form.github_url || ""}
                onChange={(e) => setForm({ ...form, github_url: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">Portfolio URL</label>
              <input
                type="url"
                value={form.portfolio_url || ""}
                onChange={(e) => setForm({ ...form, portfolio_url: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">LinkedIn URL</label>
              <input
                type="url"
                value={form.linkedin_url || ""}
                onChange={(e) => setForm({ ...form, linkedin_url: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">Skills & Job Preferences</h2>
          <div className="mt-4 space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Technical Skills (comma-separated)
              </label>
              <textarea
                rows={2}
                value={skillsText}
                onChange={(e) => setSkillsText(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Target Roles (comma-separated)
              </label>
              <textarea
                rows={2}
                value={rolesText}
                onChange={(e) => setRolesText(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-slate-600">
                  Preferred Locations (comma-separated)
                </label>
                <input
                  type="text"
                  value={locationsText}
                  onChange={(e) => setLocationsText(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600">
                  Work Modes (comma-separated)
                </label>
                <input
                  type="text"
                  value={workModesText}
                  onChange={(e) => setWorkModesText(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600">
                  Experience Preference
                </label>
                <input
                  type="text"
                  value={form.experience_preference}
                  onChange={(e) => setForm({ ...form, experience_preference: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-600">
                    Min Salary (INR/mo)
                  </label>
                  <input
                    type="number"
                    value={form.min_salary_inr}
                    onChange={(e) =>
                      setForm({ ...form, min_salary_inr: Number(e.target.value) })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600">
                    Max Salary (INR/mo)
                  </label>
                  <input
                    type="number"
                    value={form.max_salary_inr}
                    onChange={(e) =>
                      setForm({ ...form, max_salary_inr: Number(e.target.value) })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
            </div>
            <label className="inline-flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={form.salary_negotiable}
                onChange={(e) => setForm({ ...form, salary_negotiable: e.target.checked })}
              />
              Salary negotiable
            </label>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-base font-semibold text-slate-900">Sending Guardrails</h2>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Daily Send Limit (recommended: 10)
              </label>
              <input
                type="number"
                min={1}
                max={50}
                value={form.daily_send_limit}
                onChange={(e) =>
                  setForm({ ...form, daily_send_limit: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Same-Company Cooldown (days)
              </label>
              <input
                type="number"
                min={1}
                max={180}
                value={form.company_cooldown_days}
                onChange={(e) =>
                  setForm({ ...form, company_cooldown_days: Number(e.target.value) })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
        </div>

        {mutation.error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {mutation.error instanceof Error ? mutation.error.message : "Failed to save profile."}
          </div>
        )}
        {savedNotice && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
            {savedNotice}
          </div>
        )}

        <button
          type="submit"
          disabled={mutation.isPending}
          className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
        >
          <Save className="h-4 w-4" />
          {mutation.isPending ? "Saving..." : "Save Profile & Settings"}
        </button>
      </form>
    </div>
  );
}
