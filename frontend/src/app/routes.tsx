import { lazy } from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { AppLayout } from "@/layouts/AppLayout";
import { useUIStore } from '@/store';
import { GenerationOutlet } from '@/layouts/GenerationOutlet';
import { useWorkspaceTab } from '@/features/workspace/WorkspaceContext';

const BusinessHomePage = lazy(() => import('@/features/business/BusinessHomePage').then((m) => ({ default: m.BusinessHomePage })));
const CompanyProfilePage = lazy(() => import('@/features/business/CompanyProfilePage').then((m) => ({ default: m.CompanyProfilePage })));
const VideoUploadPage = lazy(() => import('@/features/business/VideoUploadPage').then((m) => ({ default: m.VideoUploadPage })));
const VideoKitPage = lazy(() => import('@/features/business/VideoKitPage').then((m) => ({ default: m.VideoKitPage })));
const OrganizerPage = lazy(() => import('@/features/organizer/pages/OrganizerPage').then((m) => ({ default: m.OrganizerPage })));

const PlaygroundPage = lazy(() =>
  import("@/features/playground/pages/PlaygroundPage").then((module) => ({ default: module.PlaygroundPage })),
);
const PlaygroundResultsPage = lazy(() =>
  import("@/features/playground/pages/PlaygroundResultsPage").then((module) => ({ default: module.PlaygroundResultsPage })),
);
const HistoryPage = lazy(() =>
  import("@/features/history/pages/HistoryPage").then((module) => ({ default: module.HistoryPage })),
);
const PostDetailsPage = lazy(() =>
  import("@/features/history/pages/PostDetailsPage").then((module) => ({ default: module.PostDetailsPage })),
);
const TopicsPage = lazy(() =>
  import("@/features/topics/pages/TopicsPage").then((module) => ({ default: module.TopicsPage })),
);
const TopicsResultsPage = lazy(() =>
  import("@/features/topics/pages/TopicsResultsPage").then((module) => ({ default: module.TopicsResultsPage })),
);
const CodeImagePage = lazy(() =>
  import("@/features/code-image/pages/CodeImagePage").then((module) => ({ default: module.CodeImagePage })),
);
const CalendarPage = lazy(() =>
  import("@/features/calendar/pages/CalendarPage").then((module) => ({ default: module.CalendarPage })),
);
const StoragePage = lazy(() =>
  import("@/features/storage/pages/StoragePage").then((module) => ({ default: module.StoragePage })),
);
const EmailGenerationPage = lazy(() =>
  import("@/features/email-generation/pages/EmailGenerationPage").then((module) => ({ default: module.EmailGenerationPage })),
);
const EmailGenerationResultsPage = lazy(() =>
  import("@/features/email-generation/pages/EmailGenerationResultsPage").then((module) => ({ default: module.EmailGenerationResultsPage })),
);
const EmailGenerationDetailPage = lazy(() =>
  import("@/features/email-generation/pages/EmailGenerationDetailPage").then((module) => ({ default: module.EmailGenerationDetailPage })),
);
const EmailHistoryPage = lazy(() =>
  import("@/features/email-generation/pages/EmailHistoryPage").then((module) => ({ default: module.EmailHistoryPage })),
);
const JobAnalysisPage = lazy(() =>
  import("@/features/job-analysis/pages/JobAnalysisPage").then((module) => ({ default: module.JobAnalysisPage })),
);
const ResumeEvaluationPage = lazy(() =>
  import("@/features/resume-evaluation/pages/ResumeEvaluationPage").then((module) => ({ default: module.ResumeEvaluationPage })),
);
const JobAnalysisResultsPage = lazy(() =>
  import("@/features/job-analysis/pages/JobAnalysisResultsPage").then((module) => ({ default: module.JobAnalysisResultsPage })),
);
const JobAnalysisHistoryPage = lazy(() =>
  import("@/features/job-analysis/pages/JobAnalysisHistoryPage").then((module) => ({ default: module.JobAnalysisHistoryPage })),
);
const JobAnalysisDetailPage = lazy(() =>
  import("@/features/job-analysis/pages/JobAnalysisDetailPage").then((module) => ({ default: module.JobAnalysisDetailPage })),
);
const AuditPage = lazy(() =>
  import("@/features/audit/pages/AuditPage").then((module) => ({ default: module.AuditPage })),
);
const SettingsPage = lazy(() =>
  import("@/features/settings/pages/SettingsPage").then((module) => ({ default: module.SettingsPage })),
);

// Redireciona rotas antigas (com :id) para a nova estrutura
function LegacyEmailDetailRedirect() {
  const { id } = useParams<{ id: string }>();
  return <Navigate to={`/emails/history/${id}`} replace />;
}

function LegacyPostRedirect() {
  const { id } = useParams<{ id: string }>();
  return <Navigate to={`/history/posts/${id}`} replace />;
}

function LegacyEditorRedirect() {
  const { id } = useParams<{ id: string }>();
  return <Navigate to={`/history/posts/${id}`} replace />;
}

export function AppRoutes({ withLayout = true }: { withLayout?: boolean }) {
  return (
    <Routes>
      <Route element={withLayout ? <AppLayout /> : <GenerationOutlet />}>
        {/* Dashboard */}
        <Route path="/" element={<ModeEntry />} />
        <Route path="/business" element={<BusinessHomePage />} />
        <Route path="/business/company-profile" element={<CompanyProfilePage />} />
        <Route path="/business/create" element={<VideoUploadPage />} />
        <Route path="/business/history" element={<BusinessHomePage history />} />
        <Route path="/business/kits/:id" element={<VideoKitPage />} />
        <Route path="/business/posts" element={<OrganizerPage />} />
        <Route path="/playground" element={<PlaygroundPage />} />
        <Route path="/playground/results" element={<PlaygroundResultsPage />} />

        {/* Topics */}
        <Route path="/topics" element={<TopicsPage />} />
        <Route path="/topics/results" element={<TopicsResultsPage />} />

        {/* History */}
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/history/posts/:id" element={<PostDetailsPage />} />

        {/* Calendar */}
        <Route path="/calendar" element={<CalendarPage />} />

        {/* Emails */}
        <Route path="/emails" element={<EmailGenerationPage />} />
        <Route path="/emails/results" element={<EmailGenerationResultsPage />} />
        <Route path="/emails/history" element={<EmailHistoryPage />} />
        <Route path="/emails/history/:id" element={<EmailGenerationDetailPage />} />

        {/* Job Analysis */}
        <Route path="/job-analysis" element={<JobAnalysisPage />} />
        <Route path="/resume-evaluation" element={<ResumeEvaluationPage />} />
        <Route path="/job-analysis/results" element={<JobAnalysisResultsPage />} />
        <Route path="/job-analysis/history" element={<JobAnalysisHistoryPage />} />
        <Route path="/job-analysis/history/:id" element={<JobAnalysisDetailPage />} />

        {/* Tools */}
        <Route path="/tools/code-image" element={<CodeImagePage />} />
        <Route path="/tools/editor" element={<Navigate to="/history" replace />} />
        <Route path="/tools/editor/:id" element={<LegacyEditorRedirect />} />

        {/* Storage */}
        <Route path="/storage" element={<StoragePage />} />

        {/* Administration */}
        <Route path="/audit" element={<AuditPage />} />

        {/* Settings */}
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/settings/:section" element={<SettingsPage />} />

        {/* Legacy redirects: URLs antigas → nova estrutura */}
        <Route path="/email-generation" element={<Navigate to="/emails" replace />} />
        <Route path="/email-generation/results" element={<Navigate to="/emails/results" replace />} />
        <Route path="/email-generation/history" element={<Navigate to="/emails/history" replace />} />
        <Route path="/email-generation/history/:id" element={<LegacyEmailDetailRedirect />} />
        <Route path="/post/:id" element={<LegacyPostRedirect />} />
        <Route path="/posts/:id" element={<LegacyPostRedirect />} />
        <Route path="/editor/:id" element={<LegacyEditorRedirect />} />
        <Route path="/code-image" element={<Navigate to="/tools/code-image" replace />} />

        {/* Fallback */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

function ModeEntry() {
  const mode = useUIStore((state) => state.appMode);
  const tab = useWorkspaceTab();
  return <Navigate to={(tab?.mode ?? mode) === 'business' ? '/business' : '/playground'} replace />;
}
