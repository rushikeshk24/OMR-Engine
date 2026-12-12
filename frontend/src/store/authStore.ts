import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type {
  MembershipStatus,
  OrgRole,
  RbacCapability,
  User,
  UserRole,
} from '@/types/orgmind';

const ROLE_CAPABILITIES: Record<UserRole, Set<RbacCapability>> = {
  Admin: new Set([
    'ask_and_inspect',
    'verify_and_edit_decisions',
    'manage_sources',
    'configure_privacy',
    'manage_members_and_keys',
  ]),
  Editor: new Set(['ask_and_inspect', 'verify_and_edit_decisions']),
  Viewer: new Set(['ask_and_inspect']),
};

export function resolveUserOrgRole(user: User | null): OrgRole {
  if (!user) return 'EMPLOYEE';
  if (user.org_role === 'ADMIN' || user.org_role === 'EMPLOYEE') {
    return user.org_role;
  }
  return user.role === 'Admin' ? 'ADMIN' : 'EMPLOYEE';
}

export function resolveMembershipStatus(user: User | null): MembershipStatus {
  if (!user) return 'deactivated';
  return user.membership_status === 'deactivated' ? 'deactivated' : 'active';
}

interface AuthState {
  token: string | null;
  user: User | null;
  role: OrgRole;
  membershipStatus: MembershipStatus;
  isAuthenticated: boolean;
  setSession: (token: string, user: User) => void;
  updateUserWorkspace: (workspaceName: string) => void;
  logout: () => void;
  isAdmin: () => boolean;
  hasRole: (requiredRole: OrgRole) => boolean;
  hasCapability: (capability: RbacCapability) => boolean;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      user: null,
      role: 'EMPLOYEE',
      membershipStatus: 'deactivated',
      isAuthenticated: false,
      setSession: (token, user) => {
        const membershipStatus = resolveMembershipStatus(user);
        const orgRole = resolveUserOrgRole(user);
        set({
          token,
          user,
          role: orgRole,
          membershipStatus,
          isAuthenticated: Boolean(token && user && membershipStatus === 'active'),
        });
      },
      updateUserWorkspace: (workspaceName) =>
        set((state) => ({
          user: state.user ? { ...state.user, workspace_name: workspaceName } : null,
        })),
      logout: () =>
        set({
          token: null,
          user: null,
          role: 'EMPLOYEE',
          membershipStatus: 'deactivated',
          isAuthenticated: false,
        }),
      isAdmin: () => {
        const user = get().user;
        return resolveUserOrgRole(user) === 'ADMIN' && resolveMembershipStatus(user) === 'active';
      },
      hasRole: (requiredRole) => {
        const user = get().user;
        if (!user || resolveMembershipStatus(user) !== 'active') return false;
        if (requiredRole === 'EMPLOYEE') return true;
        return resolveUserOrgRole(user) === 'ADMIN';
      },
      hasCapability: (capability) => {
        const user = get().user;
        if (!user || resolveMembershipStatus(user) !== 'active') return false;
        if (user.org_role === 'ADMIN') return true;
        if (user.org_role === 'EMPLOYEE' && !ROLE_CAPABILITIES[user.role]) {
          return capability === 'ask_and_inspect';
        }
        const role = user.role ?? 'Viewer';
        return ROLE_CAPABILITIES[role]?.has(capability) ?? false;
      },
    }),
    {
      name: 'orgmind-auth',
    },
  ),
);
