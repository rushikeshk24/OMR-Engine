import { Cable, AlertCircle, Lock, RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { ApiError } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

interface EmptyStateProps {
  title: string;
  description: string;
  actionLabel?: string;
  actionTo?: string;
  onAction?: () => void;
}

export function EmptyState({
  title,
  description,
  actionLabel = 'Connect first source',
  actionTo = '/sources',
  onAction,
}: EmptyStateProps) {
  return (
    <Card className="flex flex-col items-center justify-center gap-3 p-8 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-deep-teal/10 text-deep-teal dark:text-[#419DA8]">
        <Cable className="h-6 w-6" aria-hidden="true" />
      </div>
      <div className="max-w-md space-y-1">
        <h3 className="text-base font-semibold text-foreground">{title}</h3>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      {onAction ? (
        <Button onClick={onAction}>{actionLabel}</Button>
      ) : (
        <Button asChild>
          <Link to={actionTo}>{actionLabel}</Link>
        </Button>
      )}
    </Card>
  );
}

interface ApiErrorStateProps {
  title?: string;
  error: unknown;
  onRetry?: () => void;
}

export function ApiErrorState({
  title = 'Unable to reach OrgMind API',
  error,
  onRetry,
}: ApiErrorStateProps) {
  const isForbidden = error instanceof ApiError && error.status === 403;
  const effectiveTitle = isForbidden ? 'Access restricted (403)' : title;
  const message =
    error instanceof Error
      ? error.message
      : 'Check that the FastAPI backend is running and accessible.';

  return (
    <Card
      role="alert"
      className="flex flex-col items-start justify-between gap-3 border-conflict/30 bg-conflict-tint/40 p-5 sm:flex-row sm:items-center dark:bg-conflict/10"
    >
      <div className="flex items-start gap-3">
        {isForbidden ? (
          <Lock className="mt-0.5 h-5 w-5 shrink-0 text-conflict" aria-hidden="true" />
        ) : (
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-conflict" aria-hidden="true" />
        )}
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-foreground">{effectiveTitle}</h3>
          <p className="text-xs text-muted-foreground">{message}</p>
        </div>
      </div>
      {onRetry && !isForbidden && (
        <Button type="button" size="sm" variant="outline" onClick={onRetry}>
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Retry</span>
        </Button>
      )}
    </Card>
  );
}
