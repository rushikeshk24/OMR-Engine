import { Fragment, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Lock,
  Plus,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { orgMindApi } from '@/api/client';
import { ActiveModelBadge } from '@/components/ai/ConnectionHealth';
import { CitationChip } from '@/components/shared/CitationChip';
import { ConfidenceBadge } from '@/components/shared/ConfidenceBadge';
import { ReasoningChain } from '@/components/shared/ReasoningChain';
import { RestrictedChip } from '@/components/shared/RestrictedChip';
import { getSourceMeta } from '@/components/shared/SourceChip';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/store/authStore';
import type {
  AskStageEventData,
  AskVerificationEventData,
  CitationEvent,
  ReasoningStep,
} from '@/types/orgmind';

const SUGGESTED_QUESTIONS = [
  'Why did we choose Vendor X over Vendor Y?',
  'What breaks if we change the checkout feature?',
  'Who decided the pricing model and when?',
  'Which decisions were later reversed?',
];

export function AskPage() {
  const [searchParams] = useSearchParams();
  const initialQuery = searchParams.get('q') ?? '';
  const user = useAuthStore((s) => s.user);

  const [questionInput, setQuestionInput] = useState(initialQuery);
  const [activeQuestion, setActiveQuestion] = useState<string>('');
  const [answerText, setAnswerText] = useState<string>('');
  const [reasoningSteps, setReasoningSteps] = useState<ReasoningStep[]>([]);
  const [citations, setCitations] = useState<CitationEvent[]>([]);
  const [stages, setStages] = useState<Record<string, AskStageEventData>>({});
  const [verification, setVerification] = useState<AskVerificationEventData | null>(null);
  const [insufficientEvidence, setInsufficientEvidence] = useState(false);
  const [accessRequestedNotice, setAccessRequestedNotice] = useState(false);
  const [streamedIncrementally, setStreamedIncrementally] = useState<boolean>(false);
  const [confidence, setConfidence] = useState<{ score: number; label: string } | null>(null);
  const [queryId, setQueryId] = useState<string>('current-answer');
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [highlightedCitation, setHighlightedCitation] = useState<number | null>(null);
  const [mobileSourcesOpen, setMobileSourcesOpen] = useState(false);
  const [selectedModelKey, setSelectedModelKey] = useState<string>('org-default');
  const [activeAnswerModel, setActiveAnswerModel] = useState<{
    provider_id: string;
    model_id: string;
  } | null>(null);

  const preferencesQuery = useQuery({
    queryKey: ['ai-preferences'],
    queryFn: orgMindApi.getAIPreferences,
    retry: false,
  });

  const allowList = preferencesQuery.data?.employee_selection_enabled
    ? (preferencesQuery.data.employee_allow_list ?? [])
    : [];

  useEffect(() => {
    const p = preferencesQuery.data;
    if (!p) return;
    const allowed = p.employee_selection_enabled ? (p.employee_allow_list ?? []) : [];
    if (p.employee_selection_enabled && p.preferred_chat_provider && p.preferred_chat_model) {
      const k = `${p.preferred_chat_provider}::${p.preferred_chat_model}`;
      if (allowed.some((m) => `${m.provider_id}::${m.model_id}` === k)) {
        setSelectedModelKey(k);
        return;
      }
    }
    setSelectedModelKey('org-default');
  }, [preferencesQuery.data]);

  const effectiveAnswerDefault = preferencesQuery.data?.effective_models?.answer_synthesis;
  const displayActiveModel = activeAnswerModel ?? effectiveAnswerDefault ?? null;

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
    setStages({});
    setVerification(null);
    setInsufficientEvidence(false);
    setAccessRequestedNotice(false);
    setStreamedIncrementally(false);
    setConfidence(null);
    setActiveAnswerModel(null);
    setError(null);
    setHighlightedCitation(null);
    setStreaming(true);

    let modelOpts: { provider?: string; model?: string } | undefined;
    if (selectedModelKey !== 'org-default') {
      const [provider, ...rest] = selectedModelKey.split('::');
      const model = rest.join('::');
      if (provider && model) {
        modelOpts = { provider, model };
      }
    }

    try {
      await orgMindApi.streamAsk(
        q,
        (evt) => {
          if (evt.type === 'stage') {
            setStages((prev) => ({ ...prev, [evt.data.stage]: evt.data }));
            if (evt.data.streamed_incrementally !== undefined) {
              setStreamedIncrementally(evt.data.streamed_incrementally);
            }
            if (evt.data.insufficient_evidence !== undefined) {
              setInsufficientEvidence(Boolean(evt.data.insufficient_evidence));
            }
          } else if (evt.type === 'token') {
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
          } else if (evt.type === 'verification') {
            setVerification(evt.data);
            if (evt.data.verified_answer?.trim()) {
              setAnswerText(evt.data.verified_answer);
            }
          } else if (evt.type === 'answer') {
            setInsufficientEvidence(Boolean(evt.data.insufficient_evidence));
            if (evt.data.verified_answer?.trim()) {
              setAnswerText(evt.data.verified_answer);
            }
            if (evt.data.streamed_incrementally !== undefined) {
              setStreamedIncrementally(evt.data.streamed_incrementally);
            }
            if (evt.data.query_id) {
              setQueryId(evt.data.query_id);
            }
            if (evt.data.provider_name && evt.data.model_name) {
              setActiveAnswerModel({
                provider_id: evt.data.provider_name,
                model_id: evt.data.model_name,
              });
            }
          } else if (evt.type === 'confidence') {
            setConfidence(evt.data);
          } else if (evt.type === 'done') {
            if (evt.data?.query_id) setQueryId(evt.data.query_id);
            if (evt.data?.streamed_incrementally !== undefined) {
              setStreamedIncrementally(evt.data.streamed_incrementally);
            }
          } else if (evt.type === 'error') {
            setError(evt.data.message || 'Streaming error from Ask service.');
          }
        },
        controller.signal,
        modelOpts,
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setError(
          err instanceof Error
            ? err.message
            : 'Unable to stream response from POST /ask/stream.',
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

  const unverifiedList = [
    ...(verification?.unsupported_claims ?? []),
    ...(verification?.invalid_reference_claims ?? []),
    ...(verification?.unverifiable_claims ?? []),
  ];

  const verificationBadgeVariant =
    verification?.verification_status === 'verified'
      ? 'verified'
      : verification?.verification_status === 'partially_verified'
        ? 'needsReview'
        : verification
          ? 'conflict'
          : 'secondary';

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
          if (
            c.source_id === 'restricted' ||
            c.source === 'restricted' ||
            c.snippet === 'Restricted source'
          ) {
            return (
              <article
                id={`source-panel-card-${c.index}`}
                key={`restricted-${c.index}`}
                className="rounded-card border border-border bg-muted/40 p-3.5 space-y-1.5 dark:border-slate-700"
              >
                <RestrictedChip />
                <p className="text-xs text-muted-foreground">
                  Content is hidden because your account does not have access to this source.
                </p>
              </article>
            );
          }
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
        <div className="flex flex-wrap items-center gap-2">
          {displayActiveModel && (
            <ActiveModelBadge
              providerId={displayActiveModel.provider_id}
              modelId={displayActiveModel.model_id}
              labelPrefix="Model"
            />
          )}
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
              setStages({});
              setVerification(null);
              setInsufficientEvidence(false);
              setAccessRequestedNotice(false);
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

          {!streaming &&
            (insufficientEvidence ||
              answerText.trim() === 'No accessible information found.') &&
            citations.length === 0 && (
              <Card
                role="status"
                className="p-6 text-center space-y-3 border-border bg-muted/30 dark:border-slate-700"
              >
                <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-muted text-muted-foreground">
                  <Lock className="h-5 w-5" aria-hidden="true" />
                </div>
                <div className="mx-auto max-w-md space-y-1">
                  <h2 className="text-base font-semibold text-foreground">
                    No accessible information found
                  </h2>
                  <p className="text-xs text-muted-foreground leading-relaxed">
                    No accessible information found. Related sources may exist in{' '}
                    {user?.workspace_name || 'your workspace'}, but your current permissions do not
                    include them.
                  </p>
                </div>
                <div className="pt-1 flex flex-col items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setAccessRequestedNotice((v) => !v)}
                  >
                    <ShieldCheck className="h-4 w-4 text-deep-teal" aria-hidden="true" />
                    <span>Request access from admin</span>
                  </Button>
                  {accessRequestedNotice && (
                    <p className="max-w-md rounded-md border border-border bg-card px-3 py-2 text-xs text-muted-foreground">
                      Ask your workspace Admin to add you to the relevant Slack private channel,
                      Google Group, or Drive folder and ensure Identity Mapping matches{' '}
                      <span className="font-mono">{user?.email || 'your company email'}</span>.
                    </p>
                  )}
                </div>
              </Card>
            )}

          {(streaming || answerText || reasoningSteps.length > 0 || Object.keys(stages).length > 0) && (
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
                        ? 'Running GraphRAG & Citation Verifier via SSE...'
                        : `${streamedIncrementally ? 'Token-streamed' : 'Stage-streamed verified answer'} · ${citations.length} verified source${citations.length === 1 ? '' : 's'}${queryId !== 'current-answer' ? ` · ${queryId.slice(0, 8)}` : ''}`}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {displayActiveModel && (
                    <ActiveModelBadge
                      providerId={displayActiveModel.provider_id}
                      modelId={displayActiveModel.model_id}
                    />
                  )}
                  {verification && (
                    <Badge variant={verificationBadgeVariant} className="gap-1">
                      {verification.verification_status === 'verified' ? (
                        <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      <span className="capitalize">
                        {verification.verification_status.replace(/_/g, ' ')}
                      </span>
                    </Badge>
                  )}
                  {confidence && (
                    <ConfidenceBadge
                      confidence={confidence.score}
                      statusLabel={`${confidence.label} confidence`}
                    />
                  )}
                </div>
              </header>

              {/* Pipeline stage progression bar */}
              {Object.keys(stages).length > 0 && (
                <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                  {(['routing', 'retrieval', 'synthesizing', 'verifying'] as const).map((st) => {
                    const sData = stages[st];
                    const done = sData?.status === 'completed';
                    const active = sData?.status === 'started';
                    return (
                      <span
                        key={st}
                        className={cn(
                          'inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 capitalize',
                          done
                            ? 'border-verified/30 bg-verified-tint text-on-verified-tint'
                            : active
                              ? 'border-deep-teal/40 bg-deep-teal/10 text-deep-teal'
                              : 'border-border text-muted-foreground',
                        )}
                      >
                        {done && <CheckCircle2 className="h-3 w-3" aria-hidden="true" />}
                        <span>{st}</span>
                      </span>
                    );
                  })}
                </div>
              )}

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

              {/* Citation Verification Breakdown & Unsupported Claims */}
              {verification && (
                <div className="space-y-3 border-t border-border pt-4 dark:border-slate-700">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-foreground">
                      Citation verification summary
                    </h3>
                    <span className="font-mono text-xs text-muted-foreground">
                      {verification.verification_summary.verified_count} verified ·{' '}
                      {verification.verification_summary.partially_supported_count} partial ·{' '}
                      {verification.verification_summary.unsupported_count} unsupported
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {verification.verification_explanation}
                  </p>

                  {verification.partially_supported_claims.length > 0 && (
                    <div className="rounded-md border border-needs-review/30 bg-needs-review-tint/60 p-3 space-y-1.5 text-xs">
                      <p className="font-semibold text-on-needs-review-tint">
                        Partially supported claims (qualified)
                      </p>
                      {verification.partially_supported_claims.map((c, idx) => (
                        <p key={idx} className="text-foreground">
                          • <span className="font-medium">{c.claim}</span> — {c.explanation}
                        </p>
                      ))}
                    </div>
                  )}

                  {unverifiedList.length > 0 && (
                    <div
                      role="region"
                      aria-label="Unsupported or unverified claims"
                      className="rounded-md border border-conflict/30 bg-conflict-tint/70 p-3 space-y-1.5 text-xs"
                    >
                      <p className="inline-flex items-center gap-1.5 font-semibold text-on-conflict-tint">
                        <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          Unsupported / unverified claims omitted ({unverifiedList.length})
                        </span>
                      </p>
                      {unverifiedList.map((c, idx) => (
                        <p key={idx} className="text-foreground">
                          • <span className="font-medium">{c.claim}</span> ({c.status}):{' '}
                          {c.explanation}
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              )}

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
              className="flex flex-wrap items-center gap-2 rounded-card border border-border bg-card p-2 pl-3 shadow-card focus-within:border-deep-teal dark:border-slate-700"
            >
              <Input
                value={questionInput}
                onChange={(e) => setQuestionInput(e.target.value)}
                placeholder="Ask a question about your organization's decisions..."
                aria-label="Ask OrgMind a question"
                className="min-w-[200px] flex-1 border-0 bg-transparent shadow-none focus-visible:ring-0"
              />
              {allowList.length > 0 && (
                <Select value={selectedModelKey} onValueChange={setSelectedModelKey}>
                  <SelectTrigger
                    aria-label="Ask AI model selector"
                    className="h-8 w-auto min-w-[165px] max-w-[230px] font-mono text-xs"
                  >
                    <SelectValue placeholder="Org default model" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="org-default">
                      Org default
                      {effectiveAnswerDefault
                        ? ` (${effectiveAnswerDefault.model_id})`
                        : ''}
                    </SelectItem>
                    {allowList.map((m) => {
                      const k = `${m.provider_id}::${m.model_id}`;
                      return (
                        <SelectItem key={k} value={k}>
                          {m.provider_id} · {m.model_id}
                        </SelectItem>
                      );
                    })}
                  </SelectContent>
                </Select>
              )}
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

    </div>
  );
}
