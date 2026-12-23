import { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { orgMindApi } from '@/api/client';
import { ProtectedRoute } from '@/components/auth/ProtectedRoute';
import { AppShell } from '@/components/layout/AppShell';
import { AcceptInvitePage } from '@/pages/AcceptInvitePage';
import { AgentsMonitorPage } from '@/pages/AgentsMonitorPage';
import { AskPage } from '@/pages/AskPage';
import { AuditLogPage } from '@/pages/AuditLogPage';
import { CreateOrganizationPage } from '@/pages/CreateOrganizationPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { DecisionDetailPage } from '@/pages/DecisionDetailPage';
import { DecisionExplorerPage } from '@/pages/DecisionExplorerPage';
import { IdentityMappingPage } from '@/pages/IdentityMappingPage';
import { ImpactAnalysisPage } from '@/pages/ImpactAnalysisPage';
import { KnowledgeGraphPage } from '@/pages/KnowledgeGraphPage';
import { LoginPage } from '@/pages/LoginPage';
import { MembersPage } from '@/pages/MembersPage';
import { OnboardingPage } from '@/pages/OnboardingPage';
import { PrivacyRetentionPage } from '@/pages/PrivacyRetentionPage';
import { ReviewQueuePage } from '@/pages/ReviewQueuePage';
import { SettingsPrivacyPage } from '@/pages/SettingsPrivacyPage';
import { SourceInspectorPage } from '@/pages/SourceInspectorPage';
import { SourcesPage } from '@/pages/SourcesPage';
import { useAuthStore } from '@/store/authStore';
import type { OrgRole, RbacCapability } from '@/types/orgmind';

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
  requiredRole,
  requiredCapability,
}: {
  children: React.ReactNode;
  requiredRole?: OrgRole;
  requiredCapability?: RbacCapability;
}) {
  return (
    <ProtectedRoute requiredRole={requiredRole} requiredCapability={requiredCapability}>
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
          {/* Public auth & invite onboarding */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/signup-org" element={<CreateOrganizationPage />} />
          <Route path="/invitations/:token" element={<AcceptInvitePage />} />
          <Route path="/accept-invite" element={<AcceptInvitePage />} />

          {/* Admin Setup Checklist / Onboarding Wizard */}
          <Route
            path="/onboarding"
            element={
              <ProtectedRoute requiredRole="ADMIN">
                <OnboardingPage />
              </ProtectedRoute>
            }
          />

          {/* Shared Employee + Admin Workspace Routes */}
          <Route
            path="/dashboard"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <DashboardPage />
              </ShellRoute>
            }
          />
          <Route
            path="/ask"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <AskPage />
              </ShellRoute>
            }
          />
          <Route
            path="/decisions"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <DecisionExplorerPage />
              </ShellRoute>
            }
          />
          <Route
            path="/decisions/:id"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <DecisionDetailPage />
              </ShellRoute>
            }
          />
          <Route
            path="/graph"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <KnowledgeGraphPage />
              </ShellRoute>
            }
          />
          <Route
            path="/impact"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <ImpactAnalysisPage />
              </ShellRoute>
            }
          />
          <Route
            path="/inspector"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <SourceInspectorPage />
              </ShellRoute>
            }
          />
          <Route
            path="/settings"
            element={
              <ShellRoute requiredRole="EMPLOYEE" requiredCapability="ask_and_inspect">
                <SettingsPrivacyPage />
              </ShellRoute>
            }
          />
          <Route
            path="/settings/ai"
            element={
              <ShellRoute requiredRole="ADMIN" requiredCapability="configure_privacy">
                <SettingsPrivacyPage initialTab="ai-models" />
              </ShellRoute>
            }
          />

          {/* Admin-only Management Routes (403 for Employees) */}
          <Route
            path="/sources"
            element={
              <ShellRoute requiredRole="ADMIN" requiredCapability="manage_sources">
                <SourcesPage />
              </ShellRoute>
            }
          />
          <Route
            path="/members"
            element={
              <ShellRoute requiredRole="ADMIN" requiredCapability="manage_members_and_keys">
                <MembersPage />
              </ShellRoute>
            }
          />
          <Route
            path="/agents"
            element={
              <ShellRoute requiredRole="ADMIN">
                <AgentsMonitorPage />
              </ShellRoute>
            }
          />
          <Route
            path="/review-queue"
            element={
              <ShellRoute requiredRole="ADMIN">
                <ReviewQueuePage />
              </ShellRoute>
            }
          />
          <Route
            path="/privacy"
            element={
              <ShellRoute requiredRole="ADMIN" requiredCapability="configure_privacy">
                <PrivacyRetentionPage />
              </ShellRoute>
            }
          />
          <Route
            path="/audit-log"
            element={
              <ShellRoute requiredRole="ADMIN">
                <AuditLogPage />
              </ShellRoute>
            }
          />
          <Route
            path="/identities"
            element={
              <ShellRoute requiredRole="ADMIN">
                <IdentityMappingPage />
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
