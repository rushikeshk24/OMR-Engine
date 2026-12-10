import { FileText, Hash, Mail, Video, Kanban } from 'lucide-react';
import { cn } from '@/lib/utils';

export function getSourceMeta(source: string) {
  const key = source.toLowerCase();
  if (key.includes('slack')) {
    return {
      label: 'Slack',
      chipClass:
        'bg-source-slack-tint text-on-source-slack-tint border-source-slack/20 dark:bg-[#611F69]/25 dark:text-purple-200 dark:border-purple-500/30',
      iconBg: 'bg-source-slack-tint text-source-slack dark:bg-[#611F69]/30 dark:text-purple-300',
      Icon: Hash,
    };
  }
  if (key.includes('gmail') || key.includes('mail')) {
    return {
      label: 'Gmail',
      chipClass:
        'bg-source-gmail-tint text-on-source-gmail-tint border-source-gmail/20 dark:bg-[#D93025]/25 dark:text-red-200 dark:border-red-500/30',
      iconBg: 'bg-source-gmail-tint text-source-gmail dark:bg-[#D93025]/30 dark:text-red-300',
      Icon: Mail,
    };
  }
  if (key.includes('meeting') || key.includes('zoom') || key.includes('transcript')) {
    return {
      label: 'Meetings',
      chipClass:
        'bg-source-meetings-tint text-on-source-meetings-tint border-source-meetings/20 dark:bg-[#F97316]/25 dark:text-orange-200 dark:border-orange-500/30',
      iconBg: 'bg-source-meetings-tint text-source-meetings dark:bg-[#F97316]/30 dark:text-orange-300',
      Icon: Video,
    };
  }
  if (key.includes('jira')) {
    return {
      label: 'Jira',
      chipClass:
        'bg-source-jira-tint text-on-source-jira-tint border-source-jira/20 dark:bg-[#0052CC]/25 dark:text-blue-200 dark:border-blue-500/30',
      iconBg: 'bg-source-jira-tint text-source-jira dark:bg-[#0052CC]/30 dark:text-blue-300',
      Icon: Kanban,
    };
  }
  return {
    label: key.includes('notion') ? 'Notion' : 'Docs',
    chipClass:
      'bg-source-docs-tint text-on-source-docs-tint border-source-docs/20 dark:bg-[#1A73E8]/25 dark:text-blue-200 dark:border-blue-500/30',
    iconBg: 'bg-source-docs-tint text-source-docs dark:bg-[#1A73E8]/30 dark:text-blue-300',
    Icon: FileText,
  };
}

interface SourceChipProps {
  source: string;
  label?: string;
  className?: string;
}

export function SourceChip({ source, label, className }: SourceChipProps) {
  const meta = getSourceMeta(source);
  const Icon = meta.Icon;
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 font-mono text-xs font-medium',
        meta.chipClass,
        className,
      )}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{label ?? meta.label}</span>
    </span>
  );
}
