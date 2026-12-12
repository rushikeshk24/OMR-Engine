import { useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { LogOut, Menu, Moon, Network, Search, Sun, X } from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { getMobileTabsForRole, getNavItemsForRole } from '@/components/layout/navigation';
import { RoleBadge } from '@/components/shared/RoleBadge';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { resolveUserOrgRole, useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';

export function AppShell({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const orgRole = resolveUserOrgRole(user);
  const isAdmin = orgRole === 'ADMIN';

  const navItems = getNavItemsForRole(orgRole);
  const coreNavItems = navItems.filter((item) => item.section === 'core');
  const adminNavItems = navItems.filter((item) => item.section === 'admin');
  const mobileTabs = getMobileTabsForRole(orgRole);

  const {
    theme,
    toggleTheme,
    sidebarOpen,
    setSidebarOpen,
    commandPaletteOpen,
    setCommandPaletteOpen,
    governance,
  } = useUiStore();
  const [quickQuery, setQuickQuery] = useState('');

  const { data: reviewQueue } = useQuery({
    queryKey: ['review-queue'],
    queryFn: orgMindApi.getReviewQueue,
    enabled: isAdmin,
    retry: false,
    staleTime: 60_000,
  });

  const reviewCount = isAdmin ? (reviewQueue?.length ?? 0) : 0;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCommandPaletteOpen(!commandPaletteOpen);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [commandPaletteOpen, setCommandPaletteOpen]);

  useEffect(() => {
    setSidebarOpen(false);
  }, [location.pathname, setSidebarOpen]);

  const initials =
    user?.avatar_initials ||
    (user?.name
      ? user.name
          .split(/\s+/)
          .map((n) => n[0])
          .join('')
          .slice(0, 2)
          .toUpperCase()
      : 'OM');

  const workspaceTitle = user?.workspace_name || governance.workspaceName || 'OrgMind Workspace';

  const handleGlobalSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = quickQuery.trim();
    setCommandPaletteOpen(false);
    if (!q) return;
    setQuickQuery('');
    navigate(`/ask?q=${encodeURIComponent(q)}`);
  };

  const renderNavLink = ({ to, label, Icon, showBadge }: (typeof navItems)[number]) => (
    <NavLink
      key={to}
      to={to}
      className={({ isActive }) =>
        cn(
          'flex items-center justify-between rounded-md px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-teal',
          isActive
            ? 'bg-deep-teal/10 text-deep-teal dark:bg-[#419DA8]/15 dark:text-[#419DA8]'
            : 'text-muted-foreground hover:bg-muted hover:text-foreground',
        )
      }
    >
      <span className="flex items-center gap-2.5">
        <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{label}</span>
      </span>
      {showBadge && reviewCount > 0 && (
        <Badge variant="needsReview" className="px-1.5 py-0 font-mono text-[11px]">
          {reviewCount}
        </Badge>
      )}
    </NavLink>
  );

  return (
    <div className="min-h-screen bg-org-bg text-org-text dark:bg-org-dark-bg dark:text-org-dark-text">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-deep-teal focus:px-3 focus:py-2 focus:text-sm focus:text-white"
      >
        Skip to main content
      </a>

      {sidebarOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-950/40 xl:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="Primary navigation"
        className={cn(
          'fixed inset-y-0 left-0 z-50 flex w-[248px] flex-col border-r border-border bg-card transition-transform duration-200 dark:border-slate-700 xl:translate-x-0',
          sidebarOpen ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="flex h-16 items-center justify-between border-b border-border px-4 dark:border-slate-700">
          <Link to="/dashboard" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-deep-teal text-white">
              <Network className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="text-base font-semibold tracking-tight text-foreground">OrgMind</span>
          </Link>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="xl:hidden"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close navigation menu"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>

        <nav className="flex-1 space-y-4 overflow-y-auto px-3 py-4" aria-label="Sidebar links">
          <div className="space-y-1">{coreNavItems.map(renderNavLink)}</div>

          {isAdmin && adminNavItems.length > 0 && (
            <div className="space-y-1 pt-2 border-t border-border dark:border-slate-700">
              <p className="px-3 pb-1 font-mono text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Admin
              </p>
              {adminNavItems.map(renderNavLink)}
            </div>
          )}
        </nav>

        <div className="border-t border-border p-4 dark:border-slate-700">
          <div className="rounded-md bg-slate-50 p-3 dark:bg-slate-800/60 space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate text-xs font-semibold text-foreground">{workspaceTitle}</p>
              <RoleBadge role={orgRole} />
            </div>
            <p className="font-mono text-[11px] text-muted-foreground">
              {user?.email || 'Not signed in'}
            </p>
          </div>
        </div>
      </aside>

      <div className="flex min-h-screen flex-col xl:pl-[248px]">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-border bg-card/95 px-4 backdrop-blur dark:border-slate-700 sm:px-6">
          <div className="flex flex-1 items-center gap-3">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="xl:hidden"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu className="h-5 w-5" />
            </Button>

            <Link to="/dashboard" className="flex items-center gap-2 md:hidden">
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-deep-teal text-white">
                <Network className="h-4 w-4" aria-hidden="true" />
              </span>
              <span className="text-sm font-semibold">OrgMind</span>
            </Link>

            <button
              type="button"
              onClick={() => setCommandPaletteOpen(true)}
              aria-label="Search decisions or ask OrgMind"
              className="flex h-9 w-full max-w-md items-center justify-between rounded-input border border-input bg-slate-50 px-3 text-sm text-muted-foreground transition-colors hover:border-deep-teal/50 dark:border-slate-700 dark:bg-slate-900/60"
            >
              <span className="flex items-center gap-2 truncate">
                <Search className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="truncate">Search decisions or ask OrgMind...</span>
              </span>
              <kbd className="hidden rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[11px] sm:inline-block">
                ⌘K
              </kbd>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            >
              {theme === 'dark' ? (
                <Sun className="h-4 w-4 text-amber-400" />
              ) : (
                <Moon className="h-4 w-4" />
              )}
            </Button>

            <div className="flex items-center gap-2 rounded-full border border-border bg-slate-50 py-1 pl-1.5 pr-3 dark:border-slate-700 dark:bg-slate-800">
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-deep-teal text-xs font-semibold text-white">
                {initials}
              </span>
              <span className="hidden text-xs font-medium sm:inline">
                {user?.name || 'Signed out'}
              </span>
              <RoleBadge role={orgRole} className="hidden md:inline-flex" />
            </div>

            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => {
                logout();
                navigate('/login');
              }}
              aria-label="Sign out"
              title="Sign out"
            >
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </header>

        <main
          id="main-content"
          className="mx-auto w-full max-w-[1280px] flex-1 px-4 py-6 pb-24 sm:px-6 md:pb-8"
        >
          {children}
        </main>
      </div>

      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-5 border-t border-border bg-card/95 backdrop-blur dark:border-slate-700 md:hidden"
      >
        {mobileTabs.map(({ to, label, Icon }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              cn(
                'flex flex-col items-center justify-center gap-0.5 py-2 text-[11px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-teal',
                isActive ? 'text-deep-teal dark:text-[#419DA8]' : 'text-muted-foreground',
              )
            }
          >
            <Icon className="h-5 w-5" aria-hidden="true" />
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>

      <Dialog open={commandPaletteOpen} onOpenChange={setCommandPaletteOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Search or Ask OrgMind</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleGlobalSearchSubmit} className="space-y-4">
            <Input
              autoFocus
              value={quickQuery}
              onChange={(e) => setQuickQuery(e.target.value)}
              placeholder="Ask why a vendor was chosen, or search a decision..."
              aria-label="Global search or question"
            />
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setCommandPaletteOpen(false);
                  navigate('/decisions');
                }}
              >
                Browse Decisions
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setCommandPaletteOpen(false);
                  navigate('/graph');
                }}
              >
                Open Knowledge Graph
              </Button>
              <Button type="submit" size="sm" className="ml-auto">
                Ask OrgMind
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
