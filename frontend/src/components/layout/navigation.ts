import type { ComponentType } from 'react';
import {
  Activity,
  Bot,
  Cable,
  CheckSquare,
  ClipboardCheck,
  Fingerprint,
  GitFork,
  History,
  Home,
  LayoutDashboard,
  Network,
  Settings,
  Shield,
  Sparkles,
  Users,
} from 'lucide-react';
import type { OrgRole } from '@/types/orgmind';

export interface NavItemConfig {
  to: string;
  label: string;
  Icon: ComponentType<{ className?: string }>;
  section: 'core' | 'admin';
  minRole: OrgRole;
  showBadge?: boolean;
}

export const ALL_NAV_ITEMS: NavItemConfig[] = [
  { to: '/dashboard', label: 'Home', Icon: LayoutDashboard, section: 'core', minRole: 'EMPLOYEE' },
  { to: '/ask', label: 'Ask', Icon: Sparkles, section: 'core', minRole: 'EMPLOYEE' },
  { to: '/decisions', label: 'Decisions', Icon: CheckSquare, section: 'core', minRole: 'EMPLOYEE' },
  { to: '/graph', label: 'Knowledge Graph', Icon: Network, section: 'core', minRole: 'EMPLOYEE' },
  { to: '/impact', label: 'Impact Analysis', Icon: Activity, section: 'core', minRole: 'EMPLOYEE' },
  { to: '/sources', label: 'Sources', Icon: Cable, section: 'admin', minRole: 'ADMIN' },
  { to: '/members', label: 'Members', Icon: Users, section: 'admin', minRole: 'ADMIN' },
  { to: '/agents', label: 'Agents', Icon: Bot, section: 'admin', minRole: 'ADMIN' },
  {
    to: '/review-queue',
    label: 'Review Queue',
    Icon: ClipboardCheck,
    section: 'admin',
    minRole: 'ADMIN',
    showBadge: true,
  },
  { to: '/privacy', label: 'Privacy & Retention', Icon: Shield, section: 'admin', minRole: 'ADMIN' },
  { to: '/audit-log', label: 'Audit Log', Icon: History, section: 'admin', minRole: 'ADMIN' },
  {
    to: '/identities',
    label: 'Identity Mapping',
    Icon: Fingerprint,
    section: 'admin',
    minRole: 'ADMIN',
  },
  { to: '/settings', label: 'Profile & Settings', Icon: Settings, section: 'core', minRole: 'EMPLOYEE' },
];

export function getNavItemsForRole(role: OrgRole): NavItemConfig[] {
  if (role === 'ADMIN') return ALL_NAV_ITEMS;
  return ALL_NAV_ITEMS.filter((item) => item.minRole === 'EMPLOYEE');
}

export function getMobileTabsForRole(role: OrgRole) {
  const base = [
    { to: '/dashboard', label: 'Home', Icon: Home },
    { to: '/ask', label: 'Ask', Icon: Sparkles },
    { to: '/decisions', label: 'Decisions', Icon: CheckSquare },
    { to: '/graph', label: 'Graph', Icon: GitFork },
  ];
  if (role === 'ADMIN') {
    return [...base, { to: '/review-queue', label: 'Queue', Icon: ClipboardCheck }];
  }
  return [...base, { to: '/impact', label: 'Impact', Icon: Activity }];
}
