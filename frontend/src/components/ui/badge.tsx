import * as React from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/lib/utils';

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors',
  {
    variants: {
      variant: {
        default: 'border-transparent bg-deep-teal text-white',
        secondary: 'border-border bg-secondary text-secondary-foreground',
        verified:
          'border-verified/20 bg-verified-tint text-on-verified-tint dark:bg-verified/20 dark:text-emerald-300',
        needsReview:
          'border-needs-review/25 bg-needs-review-tint text-on-needs-review-tint dark:bg-needs-review/20 dark:text-amber-300',
        conflict:
          'border-conflict/25 bg-conflict-tint text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300',
        outline: 'border-border text-foreground',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { Badge, badgeVariants };
