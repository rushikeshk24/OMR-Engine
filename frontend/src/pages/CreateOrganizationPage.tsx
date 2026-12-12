import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Eye,
  EyeOff,
  Moon,
  Network,
  ShieldCheck,
  Sun,
} from 'lucide-react';
import { ApiError, orgMindApi } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';

const TEAM_SIZES = [
  '1-20 employees',
  '21-50 employees',
  '51-200 employees',
  '201-1,000 employees',
  '1,000+ employees',
];

export function CreateOrganizationPage() {
  const navigate = useNavigate();
  const setSession = useAuthStore((s) => s.setSession);
  const { theme, toggleTheme, updateGovernance, setOnboardingCompleted } = useUiStore();

  const [step, setStep] = useState<1 | 2>(1);
  const [adminName, setAdminName] = useState('');
  const [adminEmail, setAdminEmail] = useState('');
  const [adminPassword, setAdminPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);

  const [orgName, setOrgName] = useState('');
  const [domain, setDomain] = useState('');
  const [teamSize, setTeamSize] = useState(TEAM_SIZES[0]);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleNextStep = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!adminName.trim()) {
      setError('Please enter your full name.');
      return;
    }
    if (!adminEmail.trim() || !adminEmail.includes('@')) {
      setError('Please enter a valid work email address.');
      return;
    }
    if (adminPassword.length < 8) {
      setError('Password must be at least 8 characters long.');
      return;
    }
    if (!domain.trim() && adminEmail.includes('@')) {
      setDomain(adminEmail.split('@')[1]?.trim().toLowerCase() ?? '');
    }
    setStep(2);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (orgName.trim().length < 2) {
      setError('Organization name must be at least 2 characters.');
      return;
    }
    if (!domain.trim().includes('.')) {
      setError('Please enter a valid company domain (e.g. acme.com).');
      return;
    }

    setSubmitting(true);
    try {
      const res = await orgMindApi.signupOrg({
        org_name: orgName.trim(),
        domain: domain.trim().toLowerCase(),
        admin_name: adminName.trim(),
        admin_email: adminEmail.trim().toLowerCase(),
        admin_password: adminPassword,
      });
      setSession(res.access_token, {
        ...res.user,
        org_role: res.membership.role,
        membership_status: res.membership.status,
      });
      updateGovernance({
        workspaceName: res.workspace.name,
        domain: res.workspace.domain ?? domain.trim().toLowerCase(),
      });
      setOnboardingCompleted(false);
      navigate('/onboarding', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError('Unable to create organization. Check backend connectivity.');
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
          <Badge variant="outline" className="font-mono">
            Admin setup
          </Badge>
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
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">
            Create your organization
          </h1>
          <p className="text-sm text-muted-foreground">
            Set up OrgMind as your workspace&apos;s permission-aware decision memory.
          </p>
        </div>

        <div className="flex items-center justify-center gap-3 text-xs">
          <span
            className={`rounded-full px-3 py-1 font-mono font-medium ${
              step === 1
                ? 'bg-deep-teal text-white'
                : 'bg-verified-tint text-on-verified-tint dark:bg-verified/20 dark:text-green-300'
            }`}
          >
            1. Your account
          </span>
          <span className="h-px w-6 bg-border" aria-hidden="true" />
          <span
            className={`rounded-full px-3 py-1 font-mono font-medium ${
              step === 2 ? 'bg-deep-teal text-white' : 'bg-muted text-muted-foreground'
            }`}
          >
            2. Organization
          </span>
        </div>

        <Card className="p-6 space-y-5">
          {step === 1 ? (
            <form onSubmit={handleNextStep} className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="signup-name" className="text-xs font-medium text-foreground">
                  Your name
                </label>
                <Input
                  id="signup-name"
                  value={adminName}
                  onChange={(e) => setAdminName(e.target.value)}
                  placeholder="Elena Rostova"
                  autoComplete="name"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="signup-email" className="text-xs font-medium text-foreground">
                  Work email
                </label>
                <Input
                  id="signup-email"
                  type="email"
                  value={adminEmail}
                  onChange={(e) => setAdminEmail(e.target.value)}
                  placeholder="elena@acmecorp.com"
                  autoComplete="email"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="signup-password" className="text-xs font-medium text-foreground">
                  Password
                </label>
                <div className="relative">
                  <Input
                    id="signup-password"
                    type={showPassword ? 'text' : 'password'}
                    value={adminPassword}
                    onChange={(e) => setAdminPassword(e.target.value)}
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

              <Button type="submit" className="w-full">
                <span>Continue to organization</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </form>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="org-name" className="text-xs font-medium text-foreground">
                  Organization name
                </label>
                <Input
                  id="org-name"
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  placeholder="Acme Robotics"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="org-domain" className="text-xs font-medium text-foreground">
                  Company domain
                </label>
                <Input
                  id="org-domain"
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  placeholder="acmerobotics.com"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="team-size" className="text-xs font-medium text-foreground">
                  Team size
                </label>
                <Select value={teamSize} onValueChange={setTeamSize}>
                  <SelectTrigger id="team-size" aria-label="Team size">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {TEAM_SIZES.map((sz) => (
                      <SelectItem key={sz} value={sz}>
                        {sz}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="flex items-start gap-2.5 rounded-md border border-deep-teal/30 bg-deep-teal/5 p-3 text-xs text-muted-foreground dark:bg-deep-teal/15">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-deep-teal" aria-hidden="true" />
                <span>
                  You will start as the workspace <strong>Admin</strong>. You can invite teammates
                  after connecting company tools.
                </span>
              </div>

              {error && (
                <p
                  role="alert"
                  className="rounded-md border border-conflict/30 bg-conflict-tint px-3 py-2 text-xs text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300"
                >
                  {error}
                </p>
              )}

              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    setError(null);
                    setStep(1);
                  }}
                >
                  <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                  <span>Back</span>
                </Button>
                <Button type="submit" disabled={submitting} className="flex-1">
                  <Building2 className="h-4 w-4" aria-hidden="true" />
                  <span>{submitting ? 'Creating workspace...' : 'Create organization'}</span>
                </Button>
              </div>
            </form>
          )}
        </Card>

        <p className="text-center text-xs text-muted-foreground">
          Already part of a workspace?{' '}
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
