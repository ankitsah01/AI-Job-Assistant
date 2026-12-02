import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle, FileText, Trash2, Upload } from "lucide-react";
import { api } from "../services/api";

export function ResumesPage() {
  const queryClient = useQueryClient();
  const [versionName, setVersionName] = useState("Ankit Raj - Software Engineer");
  const [category, setCategory] = useState("fullstack");
  const [isDefault, setIsDefault] = useState(true);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const resumesQuery = useQuery({
    queryKey: ["resumes"],
    queryFn: api.getResumes,
  });

  const uploadMutation = useMutation({
    mutationFn: api.uploadResume,
    onSuccess: (res) => {
      setErrorMsg(null);
      setNotice(`Uploaded ${res.version_name} (${res.extracted_skills.length} skills extracted).`);
      setSelectedFile(null);
      queryClient.invalidateQueries({ queryKey: ["resumes"] });
      queryClient.invalidateQueries({ queryKey: ["profile"] });
    },
    onError: (err) => setErrorMsg(err instanceof Error ? err.message : "Upload failed"),
  });

  const defaultMutation = useMutation({
    mutationFn: api.setDefaultResume,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["resumes"] }),
  });

  const deleteMutation = useMutation({
    mutationFn: api.deleteResume,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["resumes"] }),
  });

  const handleUpload = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedFile) {
      setErrorMsg("Please select a PDF file.");
      return;
    }
    const fd = new FormData();
    fd.append("file", selectedFile);
    fd.append("version_name", versionName);
    fd.append("category", category);
    fd.append("is_default", String(isDefault));
    await uploadMutation.mutateAsync(fd);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Resume Manager</h1>
        <p className="text-sm text-slate-500">
          Upload PDF resumes (5 MB limit, magic-bytes verified). PyMuPDF extracts text & skills and attaches the actual PDF to approved applications.
        </p>
      </div>

      <form
        onSubmit={handleUpload}
        className="grid gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:grid-cols-2 lg:grid-cols-4"
      >
        <div>
          <label className="block text-xs font-medium text-slate-600">Version Name</label>
          <input
            required
            type="text"
            value={versionName}
            onChange={(e) => setVersionName(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">Role Category</label>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          >
            <option value="general">General</option>
            <option value="java">Java / Spring Boot</option>
            <option value="backend">Backend Developer</option>
            <option value="fullstack">Full Stack Developer</option>
            <option value="react">React Frontend</option>
            <option value="ai">AI / Python Engineer</option>
          </select>
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">PDF File (max 5 MB)</label>
          <input
            type="file"
            accept=".pdf,application/pdf"
            onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
            className="mt-1 w-full text-xs text-slate-600"
          />
        </div>
        <div className="flex flex-col justify-between gap-2">
          <label className="inline-flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={isDefault}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            Set as default resume
          </label>
          <button
            type="submit"
            disabled={uploadMutation.isPending}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <Upload className="h-4 w-4" />
            {uploadMutation.isPending ? "Uploading..." : "Upload PDF"}
          </button>
        </div>
      </form>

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

      {resumesQuery.isLoading ? (
        <p className="text-sm text-slate-500">Loading resumes...</p>
      ) : resumesQuery.data && resumesQuery.data.items.length > 0 ? (
        <div className="space-y-3">
          {resumesQuery.data.items.map((resume) => (
            <div
              key={resume.id}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-semibold text-slate-900">
                      {resume.version_name}
                    </h3>
                    {resume.is_default && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                        <CheckCircle className="h-3 w-3" /> Default
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {resume.original_filename} • {(resume.file_size_bytes / 1024).toFixed(1)} KB •
                    Category: {resume.category}
                  </p>
                </div>

                <div className="flex items-center gap-2">
                  {!resume.is_default && (
                    <button
                      type="button"
                      onClick={() => void defaultMutation.mutateAsync(resume.id)}
                      className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      Set Default
                    </button>
                  )}
                  <a
                    href={`/api/resumes/${resume.id}/download`}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Download PDF
                  </a>
                  <button
                    type="button"
                    onClick={() => void deleteMutation.mutateAsync(resume.id)}
                    className="rounded-lg border border-red-200 p-1.5 text-red-600 hover:bg-red-50"
                    aria-label="Delete resume"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>

              {resume.extracted_skills.length > 0 && (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {resume.extracted_skills.map((skill) => (
                    <span
                      key={skill}
                      className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700"
                    >
                      {skill}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <FileText className="h-6 w-6" />
          </div>
          <h2 className="mt-3 text-base font-semibold text-slate-900">
            No PDF resumes uploaded yet
          </h2>
          <p className="mx-auto mt-1 max-w-md text-xs text-slate-500">
            Upload your PDF resume above to enable PyMuPDF skill extraction and automatic PDF attachments on approved applications.
          </p>
        </div>
      )}
    </div>
  );
}
