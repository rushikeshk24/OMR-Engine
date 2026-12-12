import type { ReactNode } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { ArrowLeft, ShieldAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { resolveUserOrgRole, useAuthStore } from '@/store/authStore';
import type { OrgRole, RbacCapability } from '@/types/orgmind';

interface ProtectedRouteProps {
  children: ReactNode;
  requiredRole?: OrgRole;
  requiredCapability?: RbacCapability;
}

export function ProtectedRoute({
  children,
  requiredRole,
  requiredCapability,
}: ProtectedRouteProps) {
  const location = useLocation();
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const user = useAuthStore((s) => s.user);
  const hasRole = useAuthStore((s) => s.hasRole);
  const hasCapability = useAuthStore((s) => s.hasCapability);
  const membershipStatus = useAuthStore((s) => s.membershipStatus);

  if (!isAuthenticated || membershipStatus === 'deactivated') {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  const orgRole = resolveUserOrgRole(user);
  const blockedByRole = Boolean(requiredRole && !hasRole(requiredRole));
  const blockedByCapability = Boolean(requiredCapability && !hasCapability(requiredCapability));

  if (blockedByRole || blockedByCapability) {
    return (
      <Card
        role="alert"
        aria-live="polite"
        className="mx-auto my-8 max-w-lg p-6 text-center space-y-3"
      >
        <ShieldAlert className="mx-auto h-8 w-8 text-conflict" aria-hidden="true" />
        <h2 className="text-lg font-semibold text-foreground">Access restricted</h2>
        <p className="text-sm text-muted-foreground">
          HTTP 403 — Your current organization role (
          <span className="font-mono font-semibold">{orgRole}</span>) does not have permission to
          access this area. Contact a workspace Admin if you need access.
        </p>
        <div className="pt-1">
          <Button asChild variant="outline" size="sm">
            <Link to="/dashboard">
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              <span>Return to Home</span>
            </Link>
          </Button>
        </div>
      </Card>
    );
  }

  return <>{children}</>;
}
