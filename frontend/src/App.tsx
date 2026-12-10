import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { AppShell } from '@/components/layout/AppShell';
import { AgentsMonitorPage } from '@/pages/AgentsMonitorPage';
import { AskPage } from '@/pages/AskPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { DecisionDetailPage } from '@/pages/DecisionDetailPage';
import { DecisionExplorerPage } from '@/pages/DecisionExplorerPage';
import { ImpactAnalysisPage } from '@/pages/ImpactAnalysisPage';
import { KnowledgeGraphPage } from '@/pages/KnowledgeGraphPage';
import { LoginPage } from '@/pages/LoginPage';
import { OnboardingPage } from '@/pages/OnboardingPage';
import { SettingsPrivacyPage } from '@/pages/SettingsPrivacyPage';
import { SourceInspectorPage } from '@/pages/SourceInspectorPage';
import { SourcesPage } from '@/pages/SourcesPage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: false,
    },
  },
});

function ShellRoute({ children }: { children: React.ReactNode }) {
  return (
    <ProtectedRoute>
      <AppShell>{children}</AppShell>
    </ProtectedRoute>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/onboarding"
            element={
              <ProtectedRoute>
                <OnboardingPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/dashboard"
            element={
              <ShellRoute>
                <DashboardPage />
              </ShellRoute>
            }
          />
          <Route
            path="/ask"
            element={
              <ShellRoute>
                <AskPage />
              </ShellRoute>
            }
          />
          <Route
            path="/decisions"
            element={
              <ShellRoute>
                <DecisionExplorerPage />
              </ShellRoute>
            }
          />
          <Route
            path="/decisions/:id"
            element={
              <ShellRoute>
                <DecisionDetailPage />
              </ShellRoute>
            }
          />
          <Route
            path="/graph"
            element={
              <ShellRoute>
                <KnowledgeGraphPage />
              </ShellRoute>
            }
          />
          <Route
            path="/impact"
            element={
              <ShellRoute>
                <ImpactAnalysisPage />
              </ShellRoute>
            }
          />
          <Route
            path="/sources"
            element={
              <ShellRoute>
                <SourcesPage />
              </ShellRoute>
            }
          />
          <Route
            path="/agents"
            element={
              <ShellRoute>
                <AgentsMonitorPage />
              </ShellRoute>
            }
          />
          <Route
            path="/inspector"
            element={
              <ShellRoute>
                <SourceInspectorPage />
              </ShellRoute>
            }
          />
          <Route
            path="/settings"
            element={
              <ShellRoute>
                <SettingsPrivacyPage />
              </ShellRoute>
            }
          />
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
