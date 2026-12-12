import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Eye, EyeOff, Info, Moon, Network, Sun, UserCheck } from 'lucide-react';
import { ApiError, orgMindApi } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';

export function AcceptInvitePage() {
  const { token: paramToken } = useParams<{ token?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const setSession = useAuthStore((s) => s.setSession);
  const { theme, toggleTheme, setOnboardingCompleted } = useUiStore();

  const initialToken = paramToken || searchParams.get('token') || '';
  const [inviteToken, setInviteToken] = useState(initialToken);
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleAccept = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!inviteToken.trim()) {
      setError('Invitation token is required.');
      return;
    }
    if (!name.trim()) {
      setError('Please enter your full name.');
      return;
    }
    if (password.length < 8) {
      setError('Please set a password of at least 8 characters.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await orgMindApi.acceptInvite(inviteToken.trim(), {
        name: name.trim(),
        password,
      });
      setSession(res.access_token, {
        ...res.user,
        org_role: res.membership.role,
        membership_status: res.membership.status,
        workspace_name: res.workspace_name,
      });
      setOnboardingCompleted(true);
      navigate('/dashboard', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError('Unable to accept invitation. Please check your invite link.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col justify-between bg-org-bg p-6 dark:bg-org-dark-bg">
      <header className="mx-auto flex w-full max-w-4xl items-center justify-between">
        <Link to="/login" className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-md bg-deep-teal text-white">
            <Network className="h-5 w-5" aria-hidden="true" />
          </span>
          <span className="text-lg font-semibold text-foreground">OrgMind</span>
        </Link>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={toggleTheme}
          aria-label="Toggle theme"
        >
          {theme === 'dark' ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
        </Button>
      </header>

      <main className="mx-auto my-8 w-full max-w-md space-y-5">
        <div className="space-y-1 text-center">
          <Badge variant="outline" className="border-deep-teal/50 text-deep-teal font-mono">
            Workspace invitation
          </Badge>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Accept your workspace invite
          </h1>
          <p className="text-sm text-muted-foreground">
            Set up your profile to access your team&apos;s verified organizational memory.
          </p>
        </div>

        <Card className="p-6 space-y-4">
          <div className="flex items-start gap-2.5 rounded-md border border-deep-teal/30 bg-deep-teal/5 p-3 text-xs text-muted-foreground dark:bg-deep-teal/15">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-deep-teal" aria-hidden="true" />
            <span>
              You don&apos;t need to connect any Slack or Google accounts. Your workspace Admin has
              already configured company sources.
            </span>
          </div>

          <form onSubmit={handleAccept} className="space-y-4">
            {!paramToken && (
              <div className="space-y-1.5">
                <label htmlFor="invite-token" className="text-xs font-medium text-foreground">
                  Invitation token
                </label>
                <Input
                  id="invite-token"
                  value={inviteToken}
                  onChange={(e) => setInviteToken(e.target.value)}
                  placeholder="Paste invitation token from email"
                />
              </div>
            )}

            <div className="space-y-1.5">
              <label htmlFor="accept-name" className="text-xs font-medium text-foreground">
                Full name
              </label>
              <Input
                id="accept-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Maya Lin"
                autoComplete="name"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="accept-password" className="text-xs font-medium text-foreground">
                Set password
              </label>
              <div className="relative">
                <Input
                  id="accept-password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  autoComplete="new-password"
                  className="pr-10"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-2.5 top-2.5 text-muted-foreground hover:text-foreground"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {error && (
              <p
                role="alert"
                className="rounded-md border border-conflict/30 bg-conflict-tint px-3 py-2 text-xs text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300"
              >
                {error}
              </p>
            )}

            <Button type="submit" disabled={submitting} className="w-full">
              <UserCheck className="h-4 w-4" aria-hidden="true" />
              <span>{submitting ? 'Joining workspace...' : 'Join workspace'}</span>
            </Button>
          </form>
        </Card>

        <p className="text-center text-xs text-muted-foreground">
          Already have an account?{' '}
          <Link to="/login" className="font-medium text-deep-teal hover:underline dark:text-[#419DA8]">
            Sign in
          </Link>
        </p>
      </main>

      <footer className="text-center text-xs text-muted-foreground">
        OrgMind · Enterprise Organizational Memory
      </footer>
    </div>
  );
}
