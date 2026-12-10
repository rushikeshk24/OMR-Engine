import type { Config } from 'tailwindcss';
import forms from '@tailwindcss/forms';
import animate from 'tailwindcss-animate';

const config: Config = {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        border: 'hsl(var(--border))',
        input: 'hsl(var(--input))',
        ring: 'hsl(var(--ring))',
        background: 'hsl(var(--background))',
        foreground: 'hsl(var(--foreground))',
        primary: {
          DEFAULT: 'hsl(var(--primary))',
          foreground: 'hsl(var(--primary-foreground))',
        },
        secondary: {
          DEFAULT: 'hsl(var(--secondary))',
          foreground: 'hsl(var(--secondary-foreground))',
        },
        destructive: {
          DEFAULT: 'hsl(var(--destructive))',
          foreground: 'hsl(var(--destructive-foreground))',
        },
        muted: {
          DEFAULT: 'hsl(var(--muted))',
          foreground: 'hsl(var(--muted-foreground))',
        },
        accent: {
          DEFAULT: 'hsl(var(--accent))',
          foreground: 'hsl(var(--accent-foreground))',
        },
        popover: {
          DEFAULT: 'hsl(var(--popover))',
          foreground: 'hsl(var(--popover-foreground))',
        },
        card: {
          DEFAULT: 'hsl(var(--card))',
          foreground: 'hsl(var(--card-foreground))',
        },
        // OrgMind Design Tokens (design.md §4)
        'deep-teal': '#0E7C86',
        'accent-coral': '#FF4D6D',
        'on-accent-coral': '#1E293B',
        'accent-coral-tint': '#FFECED',
        verified: '#16A34A',
        'verified-tint': '#DCFCE7',
        'on-verified-tint': '#003914',
        'needs-review': '#F59E0B',
        'needs-review-tint': '#FFEEDE',
        'on-needs-review-tint': '#472A00',
        conflict: '#DC2626',
        'conflict-tint': '#FFEDEA',
        'on-conflict-tint': '#690005',
        // Source chips (design.md §4)
        'source-slack': '#611F69',
        'source-slack-tint': '#F5ECF7',
        'on-source-slack-tint': '#4A154B',
        'source-gmail': '#D93025',
        'source-gmail-tint': '#FDECEC',
        'on-source-gmail-tint': '#8C1D18',
        'source-docs': '#1A73E8',
        'source-docs-tint': '#E8F0FE',
        'on-source-docs-tint': '#174EA6',
        'source-meetings': '#F97316',
        'source-meetings-tint': '#FFF1E6',
        'on-source-meetings-tint': '#7C2D12',
        'source-jira': '#0052CC',
        'source-jira-tint': '#E9F2FF',
        'on-source-jira-tint': '#0747A6',
        // Surface / ink tokens
        'org-bg': '#F4F7FB',
        'org-surface': '#FFFFFF',
        'org-text': '#1E293B',
        'org-muted': '#64748B',
        'org-dark-bg': '#0F172A',
        'org-dark-surface': '#1E293B',
        'org-dark-text': '#E2E8F0',
      },
      fontFamily: {
        sans: ['"Inter"', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"Spline Sans Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      borderRadius: {
        card: '12px',
        input: '8px',
        lg: '12px',
        md: '8px',
        sm: '6px',
      },
      boxShadow: {
        card: '0 1px 3px rgba(15, 23, 42, 0.08)',
      },
      spacing: {
        sidebar: '248px',
        topbar: '64px',
      },
    },
  },
  plugins: [forms, animate],
};

export default config;
