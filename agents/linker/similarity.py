"""Modular similarity, entity extraction, and conflict/supersession signal detectors."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import UTC, datetime

from agents.linker.schemas import CandidateInput, LinkerConfig, SimilarityBreakdown

_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "adopt",
        "adopted",
        "adopting",
        "agree",
        "agreed",
        "all",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "between",
        "by",
        "choose",
        "choosing",
        "chose",
        "chosen",
        "confirm",
        "confirmed",
        "decided",
        "decision",
        "decisions",
        "due",
        "final",
        "finalized",
        "for",
        "from",
        "have",
        "in",
        "instead",
        "into",
        "is",
        "it",
        "its",
        "more",
        "no",
        "not",
        "of",
        "on",
        "or",
        "our",
        "over",
        "pick",
        "picked",
        "select",
        "selected",
        "selecting",
        "should",
        "switch",
        "switched",
        "than",
        "that",
        "the",
        "their",
        "this",
        "to",
        "use",
        "using",
        "via",
        "was",
        "we",
        "were",
        "will",
        "with",
    }
)

_GENERIC_CAPITALIZED = frozenset(
    {
        "Active",
        "Adopt",
        "Adopted",
        "Adopting",
        "Agreed",
        "Approved",
        "Because",
        "Choose",
        "Choosing",
        "Chose",
        "Confirmed",
        "Configure",
        "Current",
        "Decided",
        "Decision",
        "Disputed",
        "Enable",
        "Enabled",
        "Existing",
        "Final",
        "Finalized",
        "Future",
        "Implement",
        "Keep",
        "Meets",
        "Migrate",
        "Move",
        "Native",
        "Negotiate",
        "New",
        "Option",
        "Options",
        "Our",
        "Pick",
        "Prevents",
        "Proposal",
        "Proposed",
        "Rationale",
        "Reject",
        "Rejected",
        "Replace",
        "Replacing",
        "Reverting",
        "Reversing",
        "Select",
        "Selected",
        "Set",
        "Standardize",
        "Summary",
        "Superseded",
        "Supersedes",
        "Switch",
        "Team",
        "The",
        "This",
        "Update",
        "Upgrade",
        "Use",
        "Using",
        "Vendor",
        "We",
    }
)

_ENTITY_PHRASE_RE = re.compile(
    r"\b(?:ADR-\d+|PR-\d+|[A-Z][a-zA-Z0-9]+(?:\s+[A-Z0-9][a-zA-Z0-9.+_-]*){0,2})\b"
)
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")

_SUPERSESSION_CUE_RE = re.compile(
    r"\b(?:supersed(?:e|es|ed|ing)|replac(?:e|es|ed|ing)|revers(?:e|es|ed|ing)|"
    r"revert(?:s|ed|ing)?|deprecat(?:e|es|ed|ing)|migrat(?:e|ing)\s+(?:away\s+)?from|"
    r"mov(?:e|ing)\s+away\s+from|no\s+longer\s+(?:use|using)|instead\s+of\s+the\s+previous|"
    r"overrid(?:e|es|ing)|rollback)\b",
    re.IGNORECASE,
)

_CONFLICT_CUE_RE = re.compile(
    r"\b(?:conflict(?:s|ing)?|disagree(?:s|d|ment)?|disput(?:e|ed|ing)|objection(?:s)?|"
    r"pushback|unresolved|contradict(?:s|ory)?|veto(?:ed)?|blocked|deadlock(?:ed)?|"
    r"oppos(?:e|es|ed)|concern(?:s)?\s+remain)\b",
    re.IGNORECASE,
)


def normalize_token(word: str) -> str:
    w = word.lower().strip()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("ing"):
        return w[:-3]
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def tokenize(text: str, *, include_stopwords: bool = False) -> list[str]:
    tokens = []
    for raw in _TOKEN_RE.findall(text.lower()):
        if not include_stopwords and raw in _STOPWORDS:
            continue
        norm = normalize_token(raw)
        if len(norm) >= 2 and (include_stopwords or norm not in _STOPWORDS):
            tokens.append(norm)
    return tokens


def extract_entities(candidate: CandidateInput) -> list[str]:
    """Extract normalized entities (options, vendors, systems, ADRs, capitalized phrases)."""
    found: list[str] = []
    seen: set[str] = set()

    def _add(label: str) -> None:
        cleaned = re.sub(r"\s+", " ", label.strip()).lower()
        if not cleaned or len(cleaned) < 2 or cleaned in _STOPWORDS:
            return
        if cleaned not in seen:
            seen.add(cleaned)
            found.append(cleaned)

    for opt in candidate.options_considered:
        name = str(opt.get("name") or "").strip()
        if name:
            _add(name)

    combined = f"{candidate.title} . {candidate.summary} . {' '.join(candidate.rationale)}"
    for match in _ENTITY_PHRASE_RE.findall(combined):
        parts = [p for p in match.split() if p not in _GENERIC_CAPITALIZED]
        if not parts:
            continue
        phrase = " ".join(parts)
        if len(phrase) >= 2:
            _add(phrase)

    return found


def extract_selected_options(candidate: CandidateInput) -> set[str]:
    selected: set[str] = set()
    for opt in candidate.options_considered:
        if opt.get("selected"):
            name = re.sub(r"\s+", " ", str(opt.get("name") or "").strip().lower())
            if name:
                selected.add(name)
    return selected


def extract_rejected_options(candidate: CandidateInput) -> set[str]:
    rejected: set[str] = set()
    for opt in candidate.options_considered:
        if opt.get("selected") is False or opt.get("rejected_because"):
            name = re.sub(r"\s+", " ", str(opt.get("name") or "").strip().lower())
            if name:
                rejected.add(name)
    return rejected


def effective_timestamp(candidate: CandidateInput) -> datetime:
    """Resolve chronological decision timestamp: decided_at -> source_timestamp -> created_at."""
    for raw_ts in (candidate.decided_at, candidate.source_timestamp, candidate.created_at):
        if not raw_ts:
            continue
        txt = raw_ts.strip()
        if len(txt) == 10:
            try:
                return datetime.fromisoformat(txt).replace(tzinfo=UTC)
            except ValueError:
                pass
        try:
            dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    return datetime(1970, 1, 1, tzinfo=UTC)


def has_supersession_cue(candidate: CandidateInput) -> bool:
    blob = f"{candidate.title} {candidate.summary} {' '.join(candidate.rationale)}"
    return bool(_SUPERSESSION_CUE_RE.search(blob))


def has_conflict_cue(candidate: CandidateInput) -> bool:
    if candidate.decision_status == "disputed":
        return True
    blob = f"{candidate.title} {candidate.summary} {' '.join(candidate.rationale)}"
    return bool(_CONFLICT_CUE_RE.search(blob))


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def build_idf(candidates: list[CandidateInput]) -> dict[str, float]:
    n = max(1, len(candidates))
    df: Counter[str] = Counter()
    for cand in candidates:
        doc_tokens = set(
            tokenize(f"{cand.title} {cand.summary} {' '.join(cand.rationale)}")
        )
        for tok in doc_tokens:
            df[tok] += 1
    return {tok: math.log((n + 1.0) / (count + 1.0)) + 1.0 for tok, count in df.items()}


def _tfidf_cosine(tokens_a: list[str], tokens_b: list[str], idf: dict[str, float]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    ca = Counter(tokens_a)
    cb = Counter(tokens_b)
    wa = {tok: count * idf.get(tok, 1.0) for tok, count in ca.items()}
    wb = {tok: count * idf.get(tok, 1.0) for tok, count in cb.items()}
    common = set(wa) & set(wb)
    if not common:
        return 0.0
    dot = sum(wa[t] * wb[t] for t in common)
    norm_a = math.sqrt(sum(v * v for v in wa.values()))
    norm_b = math.sqrt(sum(v * v for v in wb.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return min(1.0, dot / (norm_a * norm_b))


def compute_similarity(
    a: CandidateInput,
    b: CandidateInput,
    *,
    idf: dict[str, float],
    config: LinkerConfig,
) -> SimilarityBreakdown:
    """Compute modular multi-signal similarity between two DecisionCandidates."""
    entities_a = extract_entities(a)
    entities_b = extract_entities(b)
    ent_tokens_a = {tok for e in entities_a for tok in tokenize(e)} | set(entities_a)
    ent_tokens_b = {tok for e in entities_b for tok in tokenize(e)} | set(entities_b)

    exact_shared = sorted(set(entities_a) & set(entities_b))
    entity_overlap = max(
        jaccard(set(entities_a), set(entities_b)),
        jaccard(ent_tokens_a, ent_tokens_b) * 0.9,
    )

    doc_a = tokenize(f"{a.title} {a.summary} {' '.join(a.rationale)}")
    doc_b = tokenize(f"{b.title} {b.summary} {' '.join(b.rationale)}")
    semantic_similarity = _tfidf_cosine(doc_a, doc_b, idf)

    title_rat_a = set(tokenize(f"{a.title} {' '.join(a.rationale)}"))
    title_rat_b = set(tokenize(f"{b.title} {' '.join(b.rationale)}"))
    title_rationale_similarity = jaccard(title_rat_a, title_rat_b)

    # Non-entity topic tokens measure whether both talk about the same action/problem
    # rather than just mentioning the same vendor/system.
    non_ent_a = {t for t in tokenize(f"{a.title} {a.summary} {' '.join(a.rationale)}") if t not in ent_tokens_a}
    non_ent_b = {t for t in tokenize(f"{b.title} {b.summary} {' '.join(b.rationale)}") if t not in ent_tokens_b}
    non_entity_topic_similarity = jaccard(non_ent_a, non_ent_b)

    dt_a = effective_timestamp(a)
    dt_b = effective_timestamp(b)
    delta_days = abs((dt_b - dt_a).total_seconds()) / 86400.0
    if delta_days <= config.time_window_days:
        time_proximity = max(0.0, 1.0 - (delta_days / float(config.time_window_days)))
    else:
        time_proximity = 0.0

    # Shared evidence & source relationships
    shared_evidence_score = 0.0
    src_ids_a = {a.source_id} | {str(ev.get("source_id") or "") for ev in a.evidence}
    src_ids_b = {b.source_id} | {str(ev.get("source_id") or "") for ev in b.evidence}
    src_ids_a.discard("")
    src_ids_b.discard("")
    if src_ids_a & src_ids_b:
        shared_evidence_score = 1.0
    elif (
        a.channel_or_subject
        and b.channel_or_subject
        and a.channel_or_subject.strip().lower() == b.channel_or_subject.strip().lower()
    ):
        shared_evidence_score = 0.65
    elif set(a.decided_by) & set(b.decided_by):
        shared_evidence_score = 0.35

    sel_a = extract_selected_options(a)
    sel_b = extract_selected_options(b)
    same_selected_bonus = (
        0.10
        if (
            sel_a
            and sel_b
            and bool(sel_a & sel_b)
            and (title_rationale_similarity >= 0.30 or non_entity_topic_similarity >= 0.25)
        )
        else 0.0
    )

    composite_score = (
        0.30 * entity_overlap
        + 0.30 * semantic_similarity
        + 0.27 * title_rationale_similarity
        + 0.13 * time_proximity
        + 0.06 * shared_evidence_score
        + same_selected_bonus
    )
    composite_score = round(min(1.0, max(0.0, composite_score)), 4)

    return SimilarityBreakdown(
        entity_overlap=round(entity_overlap, 4),
        semantic_similarity=round(semantic_similarity, 4),
        title_rationale_similarity=round(title_rationale_similarity, 4),
        non_entity_topic_similarity=round(non_entity_topic_similarity, 4),
        time_proximity=round(time_proximity, 4),
        shared_evidence_score=round(shared_evidence_score, 4),
        composite_score=composite_score,
        shared_entities=exact_shared,
        time_delta_days=round(delta_days, 2),
    )
