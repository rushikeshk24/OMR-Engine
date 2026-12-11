import { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { orgMindApi } from '@/api/client';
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
import { useAuthStore } from '@/store/authStore';
import type { RbacCapability } from '@/types/orgmind';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: false,
    },
  },
});

function SessionSync() {
  const token = useAuthStore((s) => s.token);
  const setSession = useAuthStore((s) => s.setSession);
  const logout = useAuthStore((s) => s.logout);

  useEffect(() => {
    if (!token) return;
    let active = true;
    orgMindApi
      .getMe()
      .then((user) => {
        if (active) setSession(token, user);
      })
      .catch(() => {
        if (active) logout();
      });
    return () => {
      active = false;
    };
  }, [token, setSession, logout]);

  return null;
}

function ShellRoute({
  children,
  requiredCapability,
}: {
  children: React.ReactNode;
  requiredCapability?: RbacCapability;
}) {
  return (
    <ProtectedRoute requiredCapability={requiredCapability}>
      <AppShell>{children}</AppShell>
    </ProtectedRoute>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <SessionSync />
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
              <ShellRoute requiredCapability="ask_and_inspect">
                <DashboardPage />
              </ShellRoute>
            }
          />
          <Route
            path="/ask"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <AskPage />
              </ShellRoute>
            }
          />
          <Route
            path="/decisions"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <DecisionExplorerPage />
              </ShellRoute>
            }
          />
          <Route
            path="/decisions/:id"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <DecisionDetailPage />
              </ShellRoute>
            }
          />
          <Route
            path="/graph"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <KnowledgeGraphPage />
              </ShellRoute>
            }
          />
          <Route
            path="/impact"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <ImpactAnalysisPage />
              </ShellRoute>
            }
          />
          <Route
            path="/sources"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <SourcesPage />
              </ShellRoute>
            }
          />
          <Route
            path="/agents"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <AgentsMonitorPage />
              </ShellRoute>
            }
          />
          <Route
            path="/inspector"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
                <SourceInspectorPage />
              </ShellRoute>
            }
          />
          <Route
            path="/settings"
            element={
              <ShellRoute requiredCapability="ask_and_inspect">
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
