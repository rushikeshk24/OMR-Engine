import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type ThemeMode = 'light' | 'dark';

interface WorkspaceGovernancePreferences {
  workspaceName: string;
  domain: string;
  primaryFocus: string;
  dataResidency: 'eu-central' | 'us-east';
  excludeDirectMessages: boolean;
  autoRedactPii: boolean;
  mirrorSourcePermissions: boolean;
  retentionDays: string;
}

interface UiState {
  theme: ThemeMode;
  sidebarOpen: boolean;
  commandPaletteOpen: boolean;
  onboardingCompleted: boolean;
  governance: WorkspaceGovernancePreferences;
  setTheme: (theme: ThemeMode) => void;
  toggleTheme: () => void;
  setSidebarOpen: (open: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;
  setOnboardingCompleted: (done: boolean) => void;
  updateGovernance: (patch: Partial<WorkspaceGovernancePreferences>) => void;
}

export const useUiStore = create<UiState>()(
  persist(
    (set, get) => ({
      theme: 'light',
      sidebarOpen: false,
      commandPaletteOpen: false,
      onboardingCompleted: false,
      governance: {
        workspaceName: 'Acme Engineering',
        domain: 'acmecorp.com',
        primaryFocus: 'Product & Engineering decisions',
        dataResidency: 'eu-central',
        excludeDirectMessages: true,
        autoRedactPii: true,
        mirrorSourcePermissions: true,
        retentionDays: '365',
      },
      setTheme: (theme) => {
        if (typeof document !== 'undefined') {
          document.documentElement.classList.toggle('dark', theme === 'dark');
        }
        set({ theme });
      },
      toggleTheme: () => {
        const next: ThemeMode = get().theme === 'dark' ? 'light' : 'dark';
        if (typeof document !== 'undefined') {
          document.documentElement.classList.toggle('dark', next === 'dark');
        }
        set({ theme: next });
      },
      setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
      setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),
      setOnboardingCompleted: (onboardingCompleted) => set({ onboardingCompleted }),
      updateGovernance: (patch) =>
        set((state) => ({
          governance: { ...state.governance, ...patch },
        })),
    }),
    {
      name: 'orgmind-ui',
      onRehydrateStorage: () => (state) => {
        if (state && typeof document !== 'undefined') {
          document.documentElement.classList.toggle('dark', state.theme === 'dark');
        }
      },
    },
  ),
);
