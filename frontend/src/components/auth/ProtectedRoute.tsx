import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { Card } from '@/components/ui/card';
import { useAuthStore } from '@/store/authStore';
import type { RbacCapability } from '@/types/orgmind';

interface ProtectedRouteProps {
  children: ReactNode;
  requiredCapability?: RbacCapability;
}

export function ProtectedRoute({ children, requiredCapability }: ProtectedRouteProps) {
  const location = useLocation();
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const hasCapability = useAuthStore((s) => s.hasCapability);
  const role = useAuthStore((s) => s.user?.role ?? 'Viewer');

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  if (requiredCapability && !hasCapability(requiredCapability)) {
    return (
      <Card className="mx-auto max-w-lg p-6 text-center space-y-2">
        <ShieldAlert className="mx-auto h-8 w-8 text-conflict" aria-hidden="true" />
        <h2 className="text-lg font-semibold">Access restricted</h2>
        <p className="text-sm text-muted-foreground">
          Your current role (<span className="font-mono font-semibold">{role}</span>) does not have
          permission to view this section. Contact a workspace Admin to update your role.
        </p>
      </Card>
    );
  }

  return <>{children}</>;
}
