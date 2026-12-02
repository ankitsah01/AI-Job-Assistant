import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { api } from "../services/api";

export function TemplatesPage() {
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["templates"],
    queryFn: api.getTemplates,
  });

  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState({
    name: "",
    category: "backend",
    subject_template: "Application for {{job_title}} – {{full_name}}",
    body_template: "",
    is_default: false,
  });

  const createMutation = useMutation({
    mutationFn: api.createTemplate,
    onSuccess: () => {
      setShowCreate(false);
      setForm({
        name: "",
        category: "backend",
        subject_template: "Application for {{job_title}} – {{full_name}}",
        body_template: "",
        is_default: false,
      });
      queryClient.invalidateQueries({ queryKey: ["templates"] });
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void createMutation.mutateAsync(form);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Email Templates</h1>
          <p className="text-sm text-slate-500">
            Reference templates used alongside Gemini AI for personalized job applications.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowCreate((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700"
        >
          <Plus className="h-4 w-4" />
          New Template
        </button>
      </div>

      {showCreate && (
        <form
          onSubmit={handleSubmit}
          className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              required
              placeholder="Template name"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <input
              required
              placeholder="Category (backend, fullstack, ai)"
              value={form.category}
              onChange={(e) => setForm({ ...form, category: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <input
            required
            placeholder="Subject template"
            value={form.subject_template}
            onChange={(e) => setForm({ ...form, subject_template: e.target.value })}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <textarea
            required
            rows={5}
            placeholder="Body template..."
            value={form.body_template}
            onChange={(e) => setForm({ ...form, body_template: e.target.value })}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
          <label className="inline-flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={form.is_default}
              onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
            />
            Set as default
          </label>
          <div>
            <button
              type="submit"
              className="rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700"
            >
              Save Template
            </button>
          </div>
        </form>
      )}

      {isLoading ? (
        <p className="text-sm text-slate-500">Loading templates...</p>
      ) : (
        <div className="space-y-4">
          {data?.map((tpl) => (
            <div
              key={tpl.id}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">{tpl.name}</h2>
                  <p className="text-xs text-slate-500">Category: {tpl.category}</p>
                </div>
                {tpl.is_default && (
                  <span className="rounded-full bg-brand-50 px-3 py-1 text-xs font-medium text-brand-700">
                    Default
                  </span>
                )}
              </div>
              <div className="mt-4 space-y-2 text-sm">
                <p className="font-medium text-slate-700">
                  Subject: <span className="font-normal text-slate-600">{tpl.subject_template}</span>
                </p>
                <pre className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-sans text-xs text-slate-700">
                  {tpl.body_template}
                </pre>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
