import { Fragment, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ExternalLink,
  Flag,
  Plus,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { CitationChip } from '@/components/shared/CitationChip';
import { ConfidenceBadge } from '@/components/shared/ConfidenceBadge';
import { ReasoningChain } from '@/components/shared/ReasoningChain';
import { getSourceMeta } from '@/components/shared/SourceChip';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import type { CitationEvent, ReasoningStep } from '@/types/orgmind';

const SUGGESTED_QUESTIONS = [
  'Why did we choose Vendor X over Vendor Y?',
  'What breaks if we change the checkout feature?',
  'Who decided the pricing model and when?',
  'Which decisions were later reversed?',
];

export function AskPage() {
  const [searchParams] = useSearchParams();
  const initialQuery = searchParams.get('q') ?? '';

  const [questionInput, setQuestionInput] = useState(initialQuery);
  const [activeQuestion, setActiveQuestion] = useState<string>('');
  const [answerText, setAnswerText] = useState<string>('');
  const [reasoningSteps, setReasoningSteps] = useState<ReasoningStep[]>([]);
  const [citations, setCitations] = useState<CitationEvent[]>([]);
  const [confidence, setConfidence] = useState<{ score: number; label: string } | null>(null);
  const [queryId, setQueryId] = useState<string>('current-answer');
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [highlightedCitation, setHighlightedCitation] = useState<number | null>(null);
  const [mobileSourcesOpen, setMobileSourcesOpen] = useState(false);

  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackReason, setFeedbackReason] = useState('');
  const [feedbackSent, setFeedbackSent] = useState(false);

  const abortRef = useRef<AbortController | null>(null);

  const runAsk = async (rawQuestion: string) => {
    const q = rawQuestion.trim();
    if (!q) return;

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setActiveQuestion(q);
    setAnswerText('');
    setReasoningSteps([]);
    setCitations([]);
    setConfidence(null);
    setError(null);
    setHighlightedCitation(null);
    setFeedbackSent(false);
    setStreaming(true);

    try {
      await orgMindApi.streamAsk(
        q,
        (evt) => {
          if (evt.type === 'token') {
            setAnswerText((prev) => prev + evt.data);
          } else if (evt.type === 'chain') {
            setReasoningSteps(evt.data);
          } else if (evt.type === 'citation') {
            setCitations((prev) => {
              const exists = prev.some((c) => c.index === evt.data.index);
              return exists
                ? prev.map((c) => (c.index === evt.data.index ? evt.data : c))
                : [...prev, evt.data].sort((a, b) => a.index - b.index);
            });
          } else if (evt.type === 'confidence') {
            setConfidence(evt.data);
          } else if (evt.type === 'done') {
            if (evt.data?.query_id) setQueryId(evt.data.query_id);
          } else if (evt.type === 'error') {
            setError(evt.data.message);
          }
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setError(
          err instanceof Error
            ? err.message
            : 'Unable to stream response from POST /ask.',
        );
      }
    } finally {
      setStreaming(false);
    }
  };

  useEffect(() => {
    if (initialQuery) {
      void runAsk(initialQuery);
    }
    return () => abortRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleCitationSelect = (c: CitationEvent) => {
    setHighlightedCitation(c.index);
    setMobileSourcesOpen(true);
    const el = document.getElementById(`source-panel-card-${c.index}`);
    el?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };

  // Render inline [n] citation chips inside streamed answer text
  const renderAnswerWithCitations = (text: string) => {
    const parts = text.split(/(\[\d+\])/g);
    return parts.map((part, idx) => {
      const m = part.match(/^\[(\d+)\]$/);
      if (!m) return <Fragment key={idx}>{part}</Fragment>;
      const num = Number(m[1]);
      const cit = citations.find((c) => c.index === num);
      if (!cit) {
        return (
          <span
            key={idx}
            className="mx-0.5 inline-flex items-center rounded-sm bg-muted px-1.5 py-0.5 font-mono text-xs"
          >
            {part}
          </span>
        );
      }
      return (
        <CitationChip
          key={idx}
          citation={cit}
          compact
          onSelect={handleCitationSelect}
          className="mx-0.5 align-baseline"
        />
      );
    });
  };

  const handleSubmitFeedback = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!feedbackReason.trim()) return;
    try {
      await orgMindApi.submitFeedback({
        target_type: 'answer',
        target_id: queryId,
        reason: feedbackReason.trim(),
      });
      setFeedbackSent(true);
      setFeedbackReason('');
      setFeedbackOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit feedback.');
    }
  };

  const renderSourcesContent = () => {
    if (citations.length === 0) {
      return (
        <p className="text-xs text-muted-foreground leading-relaxed">
          {streaming
            ? 'Verifying source spans against original messages and docs...'
            : 'Ask a question to inspect the verified source passages supporting every claim.'}
        </p>
      );
    }

    return (
      <div className="space-y-3">
        {citations.map((c) => {
          const meta = getSourceMeta(c.source);
          const isHighlighted = highlightedCitation === c.index;
          return (
            <article
              id={`source-panel-card-${c.index}`}
              key={`${c.index}-${c.source_id}`}
              className={cn(
                'rounded-card border bg-slate-50/70 p-3.5 space-y-2 transition-colors dark:border-slate-700 dark:bg-slate-800/50',
                isHighlighted && 'ring-2 ring-deep-teal',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span
                  className={cn(
                    'inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 font-mono text-xs font-medium',
                    meta.chipClass,
                  )}
                >
                  [{c.index}] {meta.label} {c.channel_or_subject || ''}
                </span>
                {c.timestamp && (
                  <span className="font-mono text-[11px] text-muted-foreground">{c.timestamp}</span>
                )}
              </div>
              <p className="text-[13px] text-foreground leading-relaxed">“{c.snippet}”</p>
              <div className="flex items-center justify-between gap-2 pt-1 text-xs">
                <span className="text-muted-foreground">{c.author || c.source_id}</span>
                <div className="flex items-center gap-3">
                  <Link
                    to={`/inspector?source_id=${encodeURIComponent(c.source_id)}${
                      c.decision_id ? `&decision_id=${encodeURIComponent(c.decision_id)}` : ''
                    }`}
                    className="font-medium text-deep-teal hover:underline dark:text-[#419DA8]"
                  >
                    Inspect provenance
                  </Link>
                  {c.url && (
                    <a
                      href={c.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
                    >
                      <span>Original</span>
                      <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight text-foreground">Ask OrgMind</h1>
          <p className="text-sm text-muted-foreground">
            Plain-English answers synthesized from GraphRAG with verified source citations.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {citations.length > 0 && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="xl:hidden"
              onClick={() => setMobileSourcesOpen(true)}
            >
              Sources ({citations.length})
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              abortRef.current?.abort();
              setActiveQuestion('');
              setAnswerText('');
              setReasoningSteps([]);
              setCitations([]);
              setConfidence(null);
              setError(null);
              setQuestionInput('');
            }}
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>New thread</span>
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3 items-start">
        {/* Main Conversation Column */}
        <section className="space-y-5 xl:col-span-2">
          {activeQuestion && (
            <div className="rounded-card border border-border bg-card p-4 dark:border-slate-700">
              <span className="font-mono text-[11px] uppercase tracking-wider text-muted-foreground">
                Question
              </span>
              <p className="mt-1 text-base font-semibold text-foreground">{activeQuestion}</p>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded-card border border-conflict/30 bg-conflict-tint px-4 py-3 text-xs text-on-conflict-tint dark:bg-conflict/20 dark:text-red-300"
            >
              {error}
            </div>
          )}

          {feedbackSent && (
            <div
              role="status"
              className="rounded-card border border-verified/30 bg-verified-tint px-4 py-2.5 text-xs text-on-verified-tint"
            >
              Feedback submitted via POST /feedback. Thank you for helping improve citation accuracy.
            </div>
          )}

          {(streaming || answerText || reasoningSteps.length > 0) && (
            <Card className="p-6 space-y-6">
              <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4 dark:border-slate-700">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-md bg-deep-teal/15 text-deep-teal dark:text-[#419DA8]">
                    <Sparkles className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div>
                    <h2 className="text-base font-semibold text-foreground">OrgMind synthesis</h2>
                    <p className="text-xs text-muted-foreground">
                      {streaming
                        ? 'Streaming verified claims via SSE...'
                        : `Based on ${citations.length} verified source${citations.length === 1 ? '' : 's'}`}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {confidence && (
                    <ConfidenceBadge
                      confidence={confidence.score}
                      statusLabel={`${confidence.label} confidence`}
                    />
                  )}
                  {!streaming && answerText && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => setFeedbackOpen(true)}
                    >
                      <Flag className="h-3.5 w-3.5 text-conflict" aria-hidden="true" />
                      <span>Mark as incorrect</span>
                    </Button>
                  )}
                </div>
              </header>

              {streaming && !answerText ? (
                <div className="space-y-2.5">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-5/6" />
                  <Skeleton className="h-4 w-2/3" />
                </div>
              ) : (
                <div className="text-[15px] leading-relaxed text-foreground whitespace-pre-wrap">
                  {renderAnswerWithCitations(answerText)}
                </div>
              )}

              <ReasoningChain steps={reasoningSteps} />

              {citations.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4 dark:border-slate-700">
                  {citations.map((c) => (
                    <CitationChip key={c.index} citation={c} onSelect={handleCitationSelect} />
                  ))}
                </div>
              )}
            </Card>
          )}

          {/* Suggested questions + Question Input */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-muted-foreground">Suggested:</span>
              {SUGGESTED_QUESTIONS.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => {
                    setQuestionInput(q);
                    void runAsk(q);
                  }}
                  className="rounded-full border border-border bg-card px-3 py-1 text-xs font-medium text-foreground transition-colors hover:border-deep-teal dark:border-slate-700"
                >
                  {q}
                </button>
              ))}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void runAsk(questionInput);
              }}
              className="flex items-center gap-2 rounded-card border border-border bg-card p-2 pl-3 shadow-card focus-within:border-deep-teal dark:border-slate-700"
            >
              <Input
                value={questionInput}
                onChange={(e) => setQuestionInput(e.target.value)}
                placeholder="Ask a question about your organization's decisions..."
                aria-label="Ask OrgMind a question"
                className="border-0 bg-transparent shadow-none focus-visible:ring-0"
              />
              {streaming ? (
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => abortRef.current?.abort()}
                >
                  <Square className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Stop</span>
                </Button>
              ) : (
                <Button type="submit" variant="coral" disabled={!questionInput.trim()}>
                  <span>Ask</span>
                  <Send className="h-4 w-4" aria-hidden="true" />
                </Button>
              )}
            </form>
          </div>
        </section>

        {/* Right Sticky Sources Panel (Desktop) */}
        <aside
          aria-label="Cited sources"
          className="hidden xl:block sticky top-24 rounded-card border border-border bg-card p-5 shadow-card dark:border-slate-700"
        >
          <header className="flex items-center justify-between border-b border-border pb-3 mb-4 dark:border-slate-700">
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-semibold text-foreground">Sources</h2>
              <Badge variant="secondary" className="font-mono">
                {citations.length}
              </Badge>
            </div>
            <span className="text-xs text-muted-foreground">Verified</span>
          </header>
          {renderSourcesContent()}
        </aside>
      </div>

      {/* Mobile Bottom Sheet for Sources (<1200px / <768px) */}
      {mobileSourcesOpen && (
        <div
          className="fixed inset-0 z-50 flex flex-col justify-end bg-slate-950/50 xl:hidden"
          onClick={() => setMobileSourcesOpen(false)}
        >
          <div
            role="dialog"
            aria-label="Cited sources sheet"
            onClick={(e) => e.stopPropagation()}
            className="max-h-[75vh] overflow-y-auto rounded-t-2xl border-t border-border bg-card p-5 space-y-4 dark:border-slate-700"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Sources ({citations.length})</h2>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={() => setMobileSourcesOpen(false)}
                aria-label="Close sources sheet"
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
            {renderSourcesContent()}
          </div>
        </div>
      )}

      {/* Feedback Dialog */}
      <Dialog open={feedbackOpen} onOpenChange={setFeedbackOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Mark answer as incorrect</DialogTitle>
            <DialogDescription>
              Reports are stored via POST /feedback to improve extraction and citation verification.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSubmitFeedback} className="space-y-4">
            <Input
              value={feedbackReason}
              onChange={(e) => setFeedbackReason(e.target.value)}
              placeholder="Explain what claim or citation is inaccurate..."
              aria-label="Feedback reason"
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setFeedbackOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="destructive" disabled={!feedbackReason.trim()}>
                Submit feedback
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
