import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { useAuth } from "./hooks/useAuth";
import { ApplicationsPage } from "./pages/ApplicationsPage";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { GmailInboxPage } from "./pages/GmailInboxPage";
import { JobsPage } from "./pages/JobsPage";
import { LoginPage } from "./pages/LoginPage";
import { MatchingPage } from "./pages/MatchingPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PdfLeadsPage } from "./pages/PdfLeadsPage";
import { ResumesPage } from "./pages/ResumesPage";
import { SettingsPage } from "./pages/SettingsPage";
import { TemplatesPage } from "./pages/TemplatesPage";

export function App() {
  const { user, isLoading, isAuthenticated, login, loginError, isLoggingIn, logout } =
    useAuth();

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-600">
        Verifying session...
      </div>
    );
  }

  if (!isAuthenticated || !user) {
    return (
      <LoginPage
        onLogin={(email, password) => login({ email, password })}
        errorMessage={loginError}
        isSubmitting={isLoggingIn}
      />
    );
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout userEmail={user.email} onLogout={() => void logout()} />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/pdf-apply" element={<PdfLeadsPage />} />
          <Route path="/gmail" element={<GmailInboxPage />} />
          <Route path="/matching" element={<MatchingPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="/resumes" element={<ResumesPage />} />
          <Route path="/applications" element={<ApplicationsPage />} />
          <Route path="/templates" element={<TemplatesPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

export default App;
