import { CheckCircle2, Circle, ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { cn } from '@/lib/utils';

export interface SetupChecklistProps {
  hasConnectedSource: boolean;
  hasConfiguredScope: boolean;
  hasInvitedMembers: boolean;
  hasConfiguredPrivacy: boolean;
}

export function SetupChecklist({
  hasConnectedSource,
  hasConfiguredScope,
  hasInvitedMembers,
  hasConfiguredPrivacy,
}: SetupChecklistProps) {
  const steps = [
    {
      id: 'connect',
      title: 'Connect sources',
      description: 'Link workspace Slack, Google Workspace, or upload meeting transcripts.',
      done: hasConnectedSource,
      to: '/sources',
      cta: 'Connect',
    },
    {
      id: 'scope',
      title: 'Choose scope',
      description: 'Select approved channels, folders, labels, and exclude private rooms.',
      done: hasConfiguredScope,
      to: '/sources',
      cta: 'Set scope',
    },
    {
      id: 'invite',
      title: 'Invite team',
      description: 'Add employees via email or CSV so teammates can ask across memory.',
      done: hasInvitedMembers,
      to: '/members',
      cta: 'Invite',
    },
    {
      id: 'privacy',
      title: 'Set privacy rules',
      description: 'Verify PII redaction, retention days, and ACL permission mirroring.',
      done: hasConfiguredPrivacy,
      to: '/privacy',
      cta: 'Configure',
    },
  ];

  const completedCount = steps.filter((s) => s.done).length;
  const pct = Math.round((completedCount / steps.length) * 100);
  const radius = 18;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (pct / 100) * circumference;

  return (
    <Card className="p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold text-foreground">Set up OrgMind</h2>
            <span className="font-mono text-xs text-muted-foreground">
              {completedCount}/{steps.length} complete
            </span>
          </div>
          <p className="text-xs text-muted-foreground">
            Connect company tools once — every employee gets permission-scoped organizational memory.
          </p>
        </div>

        <div className="flex items-center gap-3" aria-label={`Setup progress ${pct}%`}>
          <svg className="h-11 w-11 -rotate-90" viewBox="0 0 44 44" aria-hidden="true">
            <circle
              cx="22"
              cy="22"
              r={radius}
              fill="none"
              stroke="currentColor"
              strokeWidth="4"
              className="text-muted"
            />
            <circle
              cx="22"
              cy="22"
              r={radius}
              fill="none"
              stroke="currentColor"
              strokeWidth="4"
              strokeDasharray={circumference}
              strokeDashoffset={offset}
              strokeLinecap="round"
              className="text-deep-teal transition-all dark:text-[#419DA8]"
            />
          </svg>
          <span className="font-mono text-sm font-semibold text-foreground">{pct}%</span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {steps.map((step, idx) => (
          <div
            key={step.id}
            className={cn(
              'flex flex-col justify-between gap-3 rounded-card border p-3.5 transition-colors dark:border-slate-700',
              step.done ? 'bg-verified-tint/25 border-verified/30 dark:bg-verified/10' : 'bg-card',
            )}
          >
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] text-muted-foreground">Step {idx + 1}</span>
                {step.done ? (
                  <CheckCircle2 className="h-4 w-4 text-verified" aria-label="Completed" />
                ) : (
                  <Circle className="h-4 w-4 text-muted-foreground" aria-label="Pending" />
                )}
              </div>
              <p className="text-sm font-semibold text-foreground">{step.title}</p>
              <p className="text-xs text-muted-foreground leading-relaxed">{step.description}</p>
            </div>
            <Button asChild size="sm" variant={step.done ? 'outline' : 'default'} className="w-full">
              <Link to={step.to}>
                <span>{step.done ? 'Review' : step.cta}</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </Button>
          </div>
        ))}
      </div>
    </Card>
  );
}
