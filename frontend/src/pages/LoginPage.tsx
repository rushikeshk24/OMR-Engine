import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Eye, EyeOff, Moon, Network, ShieldCheck, Sun } from 'lucide-react';
import loginHero from '@/assets/login-hero.png';
import { ApiError, orgMindApi } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { resolveUserOrgRole, useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const setSession = useAuthStore((s) => s.setSession);
  const { theme, toggleTheme, onboardingCompleted } = useUiStore();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fromPath = (location.state as { from?: string } | null)?.from;

  const submitLogin = async (provider: 'password' | 'google' | 'slack') => {
    setError(null);
    if (provider !== 'password') {
      setError(
        `Single Sign-On via ${provider === 'google' ? 'Google' : 'Slack'} is not enabled on this workspace yet. Sign in with your work email and password below.`,
      );
      return;
    }
    if (!email.trim() || !password) {
      setError('Please enter your work email and password.');
      return;
    }

    setLoading(true);
    try {
      const res = await orgMindApi.login({
        email: email.trim(),
        password,
        provider,
      });
      setSession(res.access_token, res.user);
      const nextRole = resolveUserOrgRole(res.user);
      const defaultDest =
        nextRole === 'ADMIN' && !onboardingCompleted ? '/onboarding' : '/dashboard';
      navigate(fromPath || defaultDest, {
        replace: true,
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError('Unable to connect to OrgMind authentication service (/auth/login).');
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen grid grid-cols-1 lg:grid-cols-2 bg-org-bg dark:bg-org-dark-bg">
      {/* Left Hero Panel (orgmind_login) */}
      <div className="relative hidden flex-col justify-between overflow-hidden bg-slate-900 p-10 text-white lg:flex">
        <div className="relative z-10 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-md bg-deep-teal text-white">
              <Network className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <span className="text-lg font-semibold tracking-tight">OrgMind</span>
              <span className="ml-2 font-mono text-xs text-teal-300">Reasoning Engine</span>
            </div>
          </div>
          <Badge variant="outline" className="border-white/20 bg-white/10 text-white font-mono">
            Read-only · Zero training
          </Badge>
        </div>

        <div className="relative z-10 my-auto max-w-lg space-y-6">
          <div className="overflow-hidden rounded-card border border-white/15 bg-slate-950/60 shadow-2xl">
            <img
              src={loginHero}
              alt="Connected knowledge nodes forming an organizational brain"
              className="h-64 w-full object-cover"
            />
          </div>
          <div className="space-y-3">
            <h1 className="text-[28px] font-semibold leading-tight tracking-tight">
              Never lose the why behind a decision.
            </h1>
            <p className="text-[15px] leading-relaxed text-slate-300">
              OrgMind quietly connects Slack, Gmail, Docs, and Meetings into a living, source-cited
              organizational memory.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <span className="rounded-sm bg-white/10 px-2.5 py-1 font-mono text-xs text-purple-200">
              [1] Slack #arch-rfc · 12 Mar
            </span>
            <span className="rounded-sm bg-white/10 px-2.5 py-1 font-mono text-xs text-blue-200">
              [2] Notion Q2 Strategy · 18 Mar
            </span>
          </div>
        </div>

        <div className="relative z-10 flex items-center gap-2 text-xs text-slate-400">
          <ShieldCheck className="h-4 w-4 text-teal-400" aria-hidden="true" />
          <span>SOC 2 Type II · Workspace-level encryption · ACL-aware retrieval</span>
        </div>
      </div>

      {/* Right Auth Form */}
      <div className="flex flex-col justify-between p-6 sm:p-10">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 lg:hidden">
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-deep-teal text-white">
              <Network className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="font-semibold text-foreground">OrgMind</span>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="ml-auto"
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </Button>
        </div>

        <Card className="mx-auto w-full max-w-md p-6 sm:p-8 space-y-6">
          <div className="space-y-1.5">
            <h2 className="text-xl font-semibold text-foreground">Sign in to your workspace</h2>
            <p className="text-sm text-muted-foreground">
              Access your team&apos;s decision graph and verified reasoning chains.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-2.5">
            <Button
              type="button"
              variant="outline"
              disabled={loading}
              onClick={() => submitLogin('google')}
              className="w-full justify-center"
            >
              <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden="true">
                <path
                  fill="#4285F4"
                  d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
                />
                <path
                  fill="#34A853"
                  d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24Z"
                />
                <path
                  fill="#FBBC05"
                  d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14Z"
                />
                <path
                  fill="#EA4335"
                  d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96Z"
                />
              </svg>
              <span>Continue with Google</span>
            </Button>

            <Button
              type="button"
              variant="outline"
              disabled={loading}
              onClick={() => submitLogin('slack')}
              className="w-full justify-center"
            >
              <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden="true">
                <path
                  fill="#E01E5A"
                  d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52Zm1.271 0a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313Z"
                />
                <path
                  fill="#36C5F0"
                  d="M8.834 5.042a2.528 2.528 0 0 1-2.521-2.52A2.528 2.528 0 0 1 8.834 0a2.528 2.528 0 0 1 2.521 2.522v2.52H8.834Zm0 1.271a2.528 2.528 0 0 1 2.521 2.521 2.528 2.528 0 0 1-2.521 2.521H2.522A2.528 2.528 0 0 1 0 8.834a2.528 2.528 0 0 1 2.522-2.521h6.312Z"
                />
                <path
                  fill="#2EB67D"
                  d="M18.956 8.834a2.528 2.528 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.834a2.528 2.528 0 0 1-2.522 2.521h-2.522V8.834Zm-1.268 0a2.528 2.528 0 0 1-2.523 2.521 2.527 2.527 0 0 1-2.52-2.521V2.522A2.527 2.527 0 0 1 15.165 0a2.528 2.528 0 0 1 2.523 2.522v6.312Z"
                />
                <path
                  fill="#ECB22E"
                  d="M15.165 18.956a2.528 2.528 0 0 1 2.523 2.522A2.528 2.528 0 0 1 15.165 24a2.527 2.527 0 0 1-2.52-2.522v-2.522h2.52Zm0-1.268a2.527 2.527 0 0 1-2.52-2.523 2.526 2.526 0 0 1 2.52-2.52h6.313A2.527 2.527 0 0 1 24 15.165a2.528 2.528 0 0 1-2.522 2.523h-6.313Z"
                />
              </svg>
              <span>Continue with Slack</span>
            </Button>
          </div>

          <div className="relative flex items-center justify-center text-xs text-muted-foreground">
            <span className="absolute inset-x-0 h-px bg-border" />
            <span className="relative bg-card px-2">or sign in with email</span>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void submitLogin('password');
            }}
            className="space-y-4"
          >
            <div className="space-y-1.5">
              <label htmlFor="login-email" className="text-xs font-medium text-foreground">
                Work email
              </label>
              <Input
                id="login-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="elena@acmecorp.com"
                autoComplete="email"
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label htmlFor="login-password" className="text-xs font-medium text-foreground">
                  Password
                </label>
              </div>
              <div className="relative">
                <Input
                  id="login-password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  autoComplete="current-password"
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

            <Button type="submit" disabled={loading} className="w-full">
              {loading ? 'Signing in...' : 'Sign in to OrgMind'}
            </Button>
          </form>

          <p className="text-center text-xs text-muted-foreground">
            Setting up a company workspace?{' '}
            <Link to="/signup-org" className="font-medium text-deep-teal hover:underline">
              Create organization
            </Link>
            {' · '}
            <Link to="/onboarding" className="font-medium text-deep-teal hover:underline">
              Setup checklist
            </Link>
          </p>
        </Card>

        <p className="text-center text-xs text-muted-foreground">
          Protected by enterprise SSO &amp; workspace-level encryption
        </p>
      </div>
    </div>
  );
}
