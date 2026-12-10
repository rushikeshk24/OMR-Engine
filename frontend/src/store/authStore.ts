import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { RbacCapability, User, UserRole } from '@/types/orgmind';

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

interface AuthState {
  token: string | null;
  user: User | null;
  isAuthenticated: boolean;
  setSession: (token: string, user: User) => void;
  updateUserWorkspace: (workspaceName: string) => void;
  logout: () => void;
  hasCapability: (capability: RbacCapability) => boolean;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      user: null,
      isAuthenticated: false,
      setSession: (token, user) =>
        set({
          token,
          user,
          isAuthenticated: Boolean(token && user),
        }),
      updateUserWorkspace: (workspaceName) =>
        set((state) => ({
          user: state.user ? { ...state.user, workspace_name: workspaceName } : null,
        })),
      logout: () =>
        set({
          token: null,
          user: null,
          isAuthenticated: false,
        }),
      hasCapability: (capability) => {
        const role = get().user?.role ?? 'Viewer';
        return ROLE_CAPABILITIES[role]?.has(capability) ?? false;
      },
    }),
    {
      name: 'orgmind-auth',
    },
  ),
);
