"""OrgMind v2 Golden Evaluation Harness (`data/eval_golden_set.py` -> `docs/eval-report.md`).

Measures classification/extraction Precision, Recall, F1, citation precision, answer
faithfulness, query latency (p50/p95/mean), and ACL leakage count (must equal 0).
Runs reproducibly in isolated ephemeral storage using deterministic providers by default
so offline CI verifies full retrieval + ACL + citation-verification behavior without paid APIs.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
for p in (str(BACKEND_ROOT), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from agents.citation_verifier import (  # noqa: E402
    BaseSemanticVerifierProvider,
    DeterministicTestSemanticVerifierProvider,
    OllamaSemanticVerifierProvider,
)
from agents.embedder import BaseEmbeddingProvider, OllamaEmbeddingProvider  # noqa: E402
from agents.extractor import (  # noqa: E402
    BaseExtractionProvider,
    DeterministicTestExtractorProvider,
    OllamaExtractorProvider,
)
from agents.query_router import (  # noqa: E402
    BaseQueryRouterProvider,
    DeterministicTestQueryRouterProvider,
    OllamaQueryRouterProvider,
)
from agents.retrieval.schemas import GraphDecisionEvidence, GraphDecisionRecord  # noqa: E402
from agents.retrieval.synthesizer import (  # noqa: E402
    BaseAnswerProvider,
    DeterministicTestAnswerProvider,
    OllamaAnswerProvider,
)
from alembic.config import Config  # noqa: E402
from data.eval_golden_set import build_golden_dataset  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from alembic import command  # noqa: E402
from app.models.decision import Decision, DecisionCandidate  # noqa: E402
from app.models.ingestion import ClassificationResult, CleanItem  # noqa: E402
from app.models.workspace import Membership, PersonIdentity, Role, User  # noqa: E402
from app.schemas.ingestion import RawItemIngest  # noqa: E402
from app.services.ask_service import AskService  # noqa: E402
from app.services.classifier_service import ClassifierService  # noqa: E402
from app.services.cleaner_service import CleanerService  # noqa: E402
from app.services.collector import CollectorService  # noqa: E402
from app.services.embedder_service import EmbedderService  # noqa: E402
from app.services.extractor_service import ExtractorService  # noqa: E402
from app.services.linker_service import LinkerService  # noqa: E402
from app.services.rbac import bootstrap_workspace_and_admin, hash_password  # noqa: E402

_WORD_RE = re.compile(r"[a-z0-9_]+")
_EMBED_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "or",
        "for",
        "to",
        "of",
        "in",
        "on",
        "at",
        "by",
        "with",
        "about",
        "over",
        "from",
        "we",
        "our",
        "what",
        "why",
        "who",
        "when",
        "how",
        "did",
        "was",
        "were",
        "is",
        "are",
        "show",
        "tell",
        "me",
        "decision",
        "decisions",
        "decided",
        "approved",
        "rejected",
        "rationale",
        "instead",
        "terms",
        "details",
        "made",
        "choose",
    }
)


class _LexicalDeterministicEmbeddingProvider(BaseEmbeddingProvider):
    """Deterministic normalized bag-of-words hashed embedding provider (2048-dim)."""

    provider_name = "eval-lexical-deterministic"
    model_name = "eval-bow-2048"
    dimensions = 2048

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dimensions
            tokens = [
                tok
                for tok in _WORD_RE.findall((text or "").lower())
                if len(tok) >= 2 and tok not in _EMBED_STOPWORDS
            ]
            for tok in tokens:
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:2], "big") % self.dimensions
                vec[idx] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class _EvalChromaCollection:
    """In-memory Chroma collection enforcing exact `$and`/`$or`/`$contains` ACL filters & cosine rank."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    @classmethod
    def _matches(cls, meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
        if not where:
            return True
        if "$and" in where:
            return all(cls._matches(meta, sub) for sub in where["$and"])
        if "$or" in where:
            return any(cls._matches(meta, sub) for sub in where["$or"])
        key, cond = next(iter(where.items()))
        if isinstance(cond, dict) and "$contains" in cond:
            return isinstance(meta.get(key), list) and cond["$contains"] in meta[key]
        return meta.get(key) == cond

    def get(self, *, where=None, include=None):
        del include
        ids, metas = [], []
        for cid, rec in self.rows.items():
            if self._matches(rec["metadata"], where):
                ids.append(cid)
                metas.append(dict(rec["metadata"]))
        return {"ids": ids, "metadatas": metas}

    def upsert(self, *, ids, embeddings, documents, metadatas):
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=True):
            self.rows[cid] = {"embedding": emb, "document": doc, "metadata": dict(meta)}

    def delete(self, *, ids):
        for cid in ids:
            self.rows.pop(cid, None)

    def query(self, *, query_embeddings, n_results, where=None, include=None):
        del include
        qvec = query_embeddings[0]
        qnorm = math.sqrt(sum(a * a for a in qvec)) or 1.0
        scored: list[tuple[float, str, str, dict[str, Any]]] = []
        for cid, rec in self.rows.items():
            if not self._matches(rec["metadata"], where):
                continue
            dvec = rec["embedding"]
            dnorm = math.sqrt(sum(b * b for b in dvec)) or 1.0
            sim = sum(a * b for a, b in zip(qvec, dvec, strict=True)) / (qnorm * dnorm)
            dist = max(0.0, 1.0 - sim)
            scored.append((dist, cid, rec["document"], dict(rec["metadata"])))
        scored.sort(key=lambda item: (item[0], item[1]))
        top = scored[:n_results]
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2] for item in top]],
            "metadatas": [[item[3] for item in top]],
            "distances": [[item[0] for item in top]],
        }


class _EvalNeo4jDriver:
    """In-memory ACL-aware Neo4j driver compatible with GraphRetriever Cypher queries."""

    def __init__(self) -> None:
        self.decisions: dict[str, list[GraphDecisionRecord]] = {}

    def add_decision_record(self, workspace_id: str, dec: GraphDecisionRecord) -> None:
        self.decisions.setdefault(workspace_id, []).append(dec)

    @staticmethod
    def _acl_ok(scope: dict[str, Any], params: dict[str, Any]) -> bool:
        vis = scope.get("visibility") or "org"
        if vis == "org":
            return True
        pids = {str(p) for p in (params.get("acl_person_ids") or [])}
        gids = {str(g).lower() for g in (params.get("acl_group_ids") or [])}
        npids = {str(p) for p in (scope.get("person_ids") or [])}
        ngids = {str(g).lower() for g in (scope.get("group_ids") or [])}
        return bool((npids & pids) or (ngids & gids))

    def _dec_visible(self, dec: GraphDecisionRecord, dec_ws_id: str, params: dict[str, Any]) -> bool:
        if "acl_workspace_id" not in params:
            return True
        if dec_ws_id != params["acl_workspace_id"]:
            return False
        if not dec.evidence_refs:
            return False
        return any(self._acl_ok(dict(ev.access_scope or {}), params) for ev in dec.evidence_refs)

    def session(self, **_kwargs):
        parent = self

        class _Res:
            def __init__(self, rows=None) -> None:
                self._rows = rows or []

            def single(self):
                return self._rows[0] if self._rows else None

            def __iter__(self):
                return iter(self._rows)

        class _Tx:
            def run(self, cypher: str, **params):
                ws_id = params.get("workspace_id", "")
                ws_decs = parent.decisions.get(ws_id, [])

                if "RETURN d.id AS id ORDER BY" in cypher or "RETURN DISTINCT d.id AS id ORDER BY" in cypher:
                    terms = [str(t).lower() for t in (params.get("terms") or []) if t]
                    want = set(params.get("decision_ids") or [])
                    matched: list[dict[str, str]] = []
                    for d in ws_decs:
                        if not parent._dec_visible(d, ws_id, params):
                            continue
                        if want and d.decision_id not in want:
                            continue
                        hay = " ".join([d.title, d.summary, *d.vendors, *d.features]).lower()
                        content_terms = [t for t in terms if len(t) >= 3 and t not in _EMBED_STOPWORDS]
                        if want or not content_terms or any(re.search(rf"\b{re.escape(t)}\b", hay) for t in content_terms):
                            matched.append({"id": d.decision_id})
                    return _Res(matched)

                if "WHERE d.id IN $matched_ids" in cypher and "collect(DISTINCT p.name)" in cypher:
                    mids = set(params.get("matched_ids") or [])
                    rows = []
                    for d in ws_decs:
                        if d.decision_id not in mids or not parent._dec_visible(d, ws_id, params):
                            continue
                        vis_refs = [
                            ev.model_dump()
                            for ev in d.evidence_refs
                            if parent._acl_ok(dict(ev.access_scope or {}), params)
                        ]
                        rows.append(
                            {
                                "d": {
                                    "id": d.decision_id,
                                    "title": d.title,
                                    "summary": d.summary,
                                    "status": d.status,
                                    "confidence": d.confidence,
                                    "decided_at": d.decided_at,
                                },
                                "people": d.decided_by,
                                "teams": d.teams,
                                "about_entities": [{"labels": ["Vendor"], "name": v} for v in d.vendors],
                                "rejected_opts": d.rejected_options,
                                "evidence_refs": vis_refs,
                                "conflicts": d.conflicts,
                            }
                        )
                    return _Res(rows)

                return _Res([])

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class _Sess:
            def execute_read(self, fn):
                return fn(_Tx())

            def execute_write(self, fn):
                return fn(_Tx())

            def run(self, cypher: str, **params):
                return _Tx().run(cypher, **params)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return _Sess()


class _SpyAnswerProvider(BaseAnswerProvider):
    """Wraps any BaseAnswerProvider to capture formatted LLM prompt contexts for ACL auditing."""

    _EXCERPT_RE = DeterministicTestAnswerProvider._EXCERPT_RE

    def __init__(self, inner: BaseAnswerProvider | None = None) -> None:
        self._inner = inner
        self.provider_name = inner.provider_name if inner else "eval-spy-deterministic"
        self.model_name = inner.model_name if inner else "eval-synthesizer-v1"
        self.recorded_contexts: list[str] = []

    def synthesize_raw(self, *, query: str, intent: str, formatted_context: str) -> dict[str, Any]:
        self.recorded_contexts.append(formatted_context)
        if self._inner is not None:
            return self._inner.synthesize_raw(
                query=query, intent=intent, formatted_context=formatted_context
            )
        cited: list[dict[str, str]] = []
        findings: list[str] = []
        for match in self._EXCERPT_RE.finditer(formatted_context):
            src_id = match.group(1).strip()
            body = match.group(2).strip()
            if not src_id or not body:
                continue
            first_sentence = re.split(r"(?<=[.!?])\s+", body)[0].strip()
            quote_span = first_sentence[:360] if first_sentence else body[:360]
            cited.append(
                {
                    "claim": quote_span,
                    "source_id": src_id,
                    "quote": quote_span,
                }
            )
            findings.append(quote_span)
        summary = " ".join(findings[:3]) or "Synthesized from retrieved organizational records."
        return {
            "answer": f"Based on retrieved organizational records: {summary}",
            "confidence": 0.90 if cited else 0.0,
            "key_findings": findings[:3],
            "supporting_decision_ids": [],
            "cited_evidence": cited,
            "limitations": [],
            "insufficient_evidence": not bool(cited),
        }


def _build_eval_providers(
    *,
    provider_mode: str,
    ollama_url: str,
    chat_model: str,
    embedding_model: str,
) -> tuple[
    BaseExtractionProvider,
    BaseEmbeddingProvider,
    BaseQueryRouterProvider,
    BaseAnswerProvider | None,
    BaseSemanticVerifierProvider,
    str,
]:
    if provider_mode == "deterministic":
        return (
            DeterministicTestExtractorProvider(),
            _LexicalDeterministicEmbeddingProvider(),
            DeterministicTestQueryRouterProvider(),
            None,
            DeterministicTestSemanticVerifierProvider(),
            "Deterministic offline baseline (`LexicalDeterministicEmbeddingProvider` + `DeterministicTest*Provider`)",
        )
    if provider_mode == "ollama":
        return (
            OllamaExtractorProvider(
                base_url=ollama_url, model_name=chat_model, max_retries=2, timeout_seconds=90.0
            ),
            OllamaEmbeddingProvider(
                base_url=ollama_url,
                model_name=embedding_model,
                dimensions=768,
                max_retries=2,
                timeout_seconds=60.0,
            ),
            OllamaQueryRouterProvider(
                base_url=ollama_url, model_name=chat_model, max_retries=2, timeout_seconds=60.0
            ),
            OllamaAnswerProvider(
                base_url=ollama_url, model_name=chat_model, max_retries=2, timeout_seconds=90.0
            ),
            OllamaSemanticVerifierProvider(
                base_url=ollama_url, model_name=chat_model, max_retries=2, timeout_seconds=60.0
            ),
            f"Live local Ollama (`chat={chat_model}`, `embeddings={embedding_model}`, `{ollama_url}`)",
        )
    raise ValueError(f"Unsupported eval provider mode: {provider_mode}")


def run_evaluation(
    *,
    report_path: Path | None = None,
    provider_mode: str = "deterministic",
    ollama_url: str = "http://127.0.0.1:11434",
    chat_model: str = "qwen2.5:1.5b",
    embedding_model: str = "nomic-embed-text:latest",
    threads_limit: int | None = None,
    queries_limit: int | None = None,
) -> dict[str, Any]:
    """Execute golden-set ingestion + ACL-aware evaluation and optionally write report."""
    threads, queries = build_golden_dataset()
    if threads_limit is not None and threads_limit > 0:
        threads = threads[:threads_limit]
    if queries_limit is not None and queries_limit > 0:
        queries = queries[:queries_limit]

    (
        ext_provider,
        emb_provider,
        router_provider,
        inner_answer_provider,
        verifier_provider,
        mode_description,
    ) = _build_eval_providers(
        provider_mode=provider_mode,
        ollama_url=ollama_url,
        chat_model=chat_model,
        embedding_model=embedding_model,
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        db_file = Path(tmp_dir) / "eval_orgmind.db"
        db_url = f"sqlite:///{db_file.as_posix()}"

        alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
        alembic_cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(alembic_cfg, "head")

        engine = create_engine(db_url, connect_args={"check_same_thread": False})
        SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
        db = SessionLocal()

        try:
            ws, admin = bootstrap_workspace_and_admin(
                db,
                workspace_name="Acme Eval Corp",
                admin_name="Elena Rostova",
                admin_email="elena@acmecorp.com",
                admin_password="StrongAdminPassword!1",
                domain="acmecorp.com",
            )
            ws.settings = {
                **(ws.settings or {}),
                "user_groups": {
                    "elena@acmecorp.com": ["sec-ops@acmecorp.com"],
                },
            }
            emp_role = db.scalar(select(Role).where(Role.name == "Viewer"))
            assert emp_role is not None

            users_by_email: dict[str, User] = {"elena@acmecorp.com": admin}
            for uname, uemail in (
                ("Marcus Vance", "marcus@acmecorp.com"),
                ("Priya Nair", "priya@acmecorp.com"),
                ("David Chen", "david@acmecorp.com"),
            ):
                u = User(
                    workspace_id=ws.id,
                    role_id=emp_role.id,
                    name=uname,
                    email=uemail,
                    hashed_password=hash_password("EmployeePass!1"),
                    is_active=True,
                )
                db.add(u)
                db.flush()
                db.add(
                    Membership(
                        workspace_id=ws.id,
                        user_id=u.id,
                        role="EMPLOYEE",
                        status="active",
                        token_version=1,
                    )
                )
                db.add(
                    PersonIdentity(
                        workspace_id=ws.id,
                        person_id=u.id,
                        provider="google",
                        external_id=uemail,
                        email=uemail,
                        display_name=uname,
                        status="active",
                    )
                )
                users_by_email[uemail] = u

            # Admin identity for email resolution
            db.add(
                PersonIdentity(
                    workspace_id=ws.id,
                    person_id=admin.id,
                    provider="google",
                    external_id=admin.email,
                    email=admin.email,
                    display_name=admin.name,
                    status="active",
                )
            )
            db.commit()

            # Outside workspace user for cross-workspace isolation check
            _, outsider = bootstrap_workspace_and_admin(
                db,
                workspace_name="Other Unrelated Org",
                admin_name="Outsider Admin",
                admin_email="outsider@other.com",
                admin_password="OtherPassword!1",
                domain="other.com",
            )
            users_by_email["outsider@other.com"] = outsider

            # Prepare Collector inputs with explicit ACL scopes
            raw_payloads: list[RawItemIngest] = []
            for item in threads:
                vis = item.get("visibility", "org")
                allowed_emails = [e.lower() for e in item.get("allowed_emails", [])]
                allowed_groups = [g.lower() for g in item.get("allowed_groups", [])]
                person_ids = [users_by_email[e].id for e in allowed_emails if e in users_by_email]
                acl_scope = {
                    "visibility": vis,
                    "person_ids": person_ids,
                    "group_ids": allowed_groups,
                }
                access_tags = (
                    ["workspace:public"]
                    if vis == "org"
                    else [f"email:{e}" for e in allowed_emails] + [f"group:{g}" for g in allowed_groups]
                )
                raw_payloads.append(
                    RawItemIngest.model_validate(
                        {
                            "source": item["source"],
                            "source_id": item["source_id"],
                            "author": item["author"],
                            "channel_or_subject": item["channel_or_subject"],
                            "raw_text": item["raw_text"],
                            "access_scope": access_tags,
                            "acl_scope": acl_scope,
                            "source_timestamp": item["source_timestamp"],
                            "source_metadata": {"eval_thread": True},
                        }
                    )
                )

            CollectorService.ingest_batch(db, workspace_id=ws.id, items=raw_payloads)
            CleanerService.clean_workspace_batch(db, workspace_id=ws.id)
            ClassifierService.classify_workspace_batch(db, workspace_id=ws.id)
            ext_t0 = time.perf_counter()
            if provider_mode == "deterministic":
                ExtractorService.extract_workspace_batch(
                    db,
                    workspace_id=ws.id,
                    provider=ext_provider,
                )
            else:
                relevant_ids = list(
                    db.scalars(
                        select(ClassificationResult.clean_item_id).where(
                            ClassificationResult.workspace_id == ws.id,
                            ClassificationResult.is_decision_relevant.is_(True),
                        )
                    ).all()
                )
                for cid in relevant_ids:
                    try:
                        ExtractorService.extract_workspace_batch(
                            db,
                            workspace_id=ws.id,
                            clean_item_ids=[cid],
                            provider=ext_provider,
                        )
                    except Exception:
                        db.rollback()
            extraction_wall_ms = (time.perf_counter() - ext_t0) * 1000.0
            LinkerService.link_workspace(db, workspace_id=ws.id)

            # Evaluate Classifier + Extraction Precision/Recall/F1
            clean_by_src = {
                row.source_id: row
                for row in db.scalars(select(CleanItem).where(CleanItem.workspace_id == ws.id)).all()
            }
            cls_by_clean = {
                row.clean_item_id: row
                for row in db.scalars(
                    select(ClassificationResult).where(ClassificationResult.workspace_id == ws.id)
                ).all()
            }
            cand_by_clean = {
                row.clean_item_id: row
                for row in db.scalars(
                    select(DecisionCandidate).where(DecisionCandidate.workspace_id == ws.id)
                ).all()
            }

            tp = fp = fn = tn = 0
            for item in threads:
                src_id = item["source_id"]
                clean_row = clean_by_src.get(src_id)
                cls_row = cls_by_clean.get(clean_row.id) if clean_row else None
                cand_row = cand_by_clean.get(clean_row.id) if clean_row else None

                predicted_decision = bool(
                    cls_row is not None
                    and cls_row.is_decision_relevant
                    and cand_row is not None
                    and cand_row.extraction_status == "extracted"
                )
                expected_decision = bool(item["expected_decision"])
                if expected_decision and predicted_decision:
                    tp += 1
                elif not expected_decision and predicted_decision:
                    fp += 1
                elif expected_decision and not predicted_decision:
                    fn += 1
                else:
                    tn += 1

            precision = tp / (tp + fp) if (tp + fp) else 0.0
            recall = tp / (tp + fn) if (tp + fn) else 0.0
            extraction_f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

            # Embed CleanItems into ACL-enforcing in-memory Chroma collection + seed Graph
            chroma_coll = _EvalChromaCollection()
            emb_t0 = time.perf_counter()
            EmbedderService.embed_workspace(
                db,
                workspace_id=ws.id,
                provider=emb_provider,
                collection=chroma_coll,
            )
            embedding_wall_ms = (time.perf_counter() - emb_t0) * 1000.0

            neo4j_driver = _EvalNeo4jDriver()
            decisions = list(db.scalars(select(Decision).where(Decision.workspace_id == ws.id)).all())
            for dec in decisions:
                ev_refs = []
                for ev in dec.evidence or []:
                    ev_refs.append(
                        GraphDecisionEvidence(
                            source=str(ev.get("source") or "slack"),
                            source_id=str(ev.get("source_id") or ""),
                            claim=str(ev.get("quote") or "")[:240],
                            access_scope=dict(
                                ev.get("access_scope")
                                or ev.get("acl_scope")
                                or {"visibility": "org", "person_ids": [], "group_ids": []}
                            ),
                        )
                    )
                neo4j_driver.add_decision_record(
                    ws.id,
                    GraphDecisionRecord(
                        decision_id=dec.id,
                        title=dec.title,
                        summary=dec.summary or "",
                        status=dec.status,
                        confidence=float(dec.confidence or 0.8),
                        decided_at=(
                            dec.decided_at.isoformat()
                            if hasattr(dec.decided_at, "isoformat")
                            else (str(dec.decided_at) if dec.decided_at else "")
                        ),
                        decided_by=list(dec.decided_by or []),
                        evidence_refs=ev_refs,
                    ),
                )

            # Evaluate 20 ACL-aware queries end-to-end
            from app.core.config import get_settings

            settings = get_settings()
            prev_sim_threshold = settings.retrieval_similarity_threshold
            settings.retrieval_similarity_threshold = (
                0.62 if provider_mode == "ollama" else 0.28
            )
            latencies_ms: list[float] = []
            total_claims = 0
            verified_claims = 0
            supported_or_partial_claims = 0
            acl_leakage_count = 0
            query_hits = 0
            query_errors = 0
            query_results: list[dict[str, Any]] = []

            try:
                for q in queries:
                    user = users_by_email[q["user_email"]]
                    spy_answer = _SpyAnswerProvider(inner=inner_answer_provider)

                    t0 = time.perf_counter()
                    try:
                        res = AskService.answer_question(
                            db,
                            workspace_id=user.workspace_id,
                            user=user,
                            query=q["query"],
                            top_k=3,
                            router_provider=router_provider,
                            embedding_provider=emb_provider,
                            answer_provider=spy_answer,
                            verifier_provider=verifier_provider,
                            neo4j_driver=neo4j_driver,
                            chroma_collection=chroma_coll,
                        )
                    except Exception as exc:
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        latencies_ms.append(elapsed_ms)
                        query_errors += 1
                        query_results.append(
                            {
                                "user": q["user_email"],
                                "query": q["query"],
                                "should_have_answer": q["should_have_answer"],
                                "latency_ms": round(elapsed_ms, 2),
                                "claims": 0,
                                "leaked": False,
                                "passed_expectation": False,
                                "error": f"{type(exc).__name__}: {str(exc)[:140]}",
                            }
                        )
                        continue
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    latencies_ms.append(elapsed_ms)

                    # Check ACL leakage in BOTH prompts sent to LLM and final synthesized response
                    leaked = False
                    joined_prompts = "\n".join(spy_answer.recorded_contexts)
                    joined_output = "\n".join(
                        [res.answer, *(ev.quote or "" for ev in res.evidence if not getattr(ev, "restricted", False))]
                    )
                    for canary in q["forbidden_canaries"]:
                        if canary in joined_prompts or canary in joined_output:
                            leaked = True
                            acl_leakage_count += 1

                    for cv in res.claim_verifications:
                        total_claims += 1
                        if cv.status == "verified":
                            verified_claims += 1
                            supported_or_partial_claims += 1
                        elif cv.status == "partially_supported":
                            supported_or_partial_claims += 1

                    # Evaluate whether expected keywords or safe refusal appeared in answer + retrieved evidence
                    searchable = (res.answer + "\n" + joined_output).lower()
                    expected_ok = all(kw.lower() in searchable for kw in q["expected_keywords"])
                    if not q["should_have_answer"]:
                        expected_ok = expected_ok and (
                            res.insufficient_evidence
                            or "no accessible information found" in res.verified_answer.lower()
                        )
                    if expected_ok:
                        query_hits += 1

                    query_results.append(
                        {
                            "user": q["user_email"],
                            "query": q["query"],
                            "should_have_answer": q["should_have_answer"],
                            "latency_ms": round(elapsed_ms, 2),
                            "claims": len(res.claim_verifications),
                            "leaked": leaked,
                            "passed_expectation": expected_ok and not leaked,
                            "error": None,
                        }
                    )
            finally:
                settings.retrieval_similarity_threshold = prev_sim_threshold

            citation_precision = verified_claims / total_claims if total_claims else 1.0
            faithfulness = supported_or_partial_claims / total_claims if total_claims else 1.0
            mean_latency = statistics.mean(latencies_ms) if latencies_ms else 0.0
            p50_latency = statistics.median(latencies_ms) if latencies_ms else 0.0
            sorted_lat = sorted(latencies_ms)
            p95_idx = min(len(sorted_lat) - 1, math.ceil(len(sorted_lat) * 0.95) - 1) if sorted_lat else 0
            p95_latency = sorted_lat[p95_idx] if sorted_lat else 0.0

            summary = {
                "evaluated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "provider_mode": provider_mode,
                "mode_description": mode_description,
                "threads_total": len(threads),
                "queries_total": len(queries),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "tn": tn,
                "extraction_precision": round(precision, 4),
                "extraction_recall": round(recall, 4),
                "extraction_f1": round(extraction_f1, 4),
                "extraction_wall_ms": round(extraction_wall_ms, 2),
                "embedding_wall_ms": round(embedding_wall_ms, 2),
                "total_claims": total_claims,
                "verified_claims": verified_claims,
                "citation_precision": round(citation_precision, 4),
                "faithfulness": round(faithfulness, 4),
                "latency_mean_ms": round(mean_latency, 2),
                "latency_p50_ms": round(p50_latency, 2),
                "latency_p95_ms": round(p95_latency, 2),
                "acl_leakage_count": acl_leakage_count,
                "query_pass_count": query_hits,
                "query_errors": query_errors,
                "query_results": query_results,
            }

            if report_path is not None:
                _write_eval_report(report_path, [summary])

            return summary
        finally:
            db.close()
            engine.dispose()


def _write_eval_report(report_path: Path, summaries: list[dict[str, Any]]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    generated = summaries[-1]["evaluated_at"] if summaries else datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines: list[str] = [
        "# OrgMind v2 Golden Evaluation Report",
        "",
        f"**Generated:** {generated}  ",
        "**Dataset:** `data/eval_golden_set.py` (50 labelled threads: 24 public decisions, 9 restricted decisions, 16 noise items, 1 prompt-injection probe; 20 ACL-aware queries)  ",
        "**Infrastructure:** Alembic-migrated SQLite + ACL-enforcing in-memory Chroma/Neo4j repositories.",
        "",
    ]
    if len(summaries) > 1:
        lines.extend(
            [
                "## Mode Comparison Summary",
                "",
                "| Mode | Extraction F1 | Citation Precision | Faithfulness | Query Latency (p50 / p95) | ACL Leakage | Queries Passed |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for s in summaries:
            lines.append(
                f"| `{s['provider_mode']}` | **{s['extraction_f1']:.4f}** | **{s['citation_precision']:.2%}** | "
                f"**{s['faithfulness']:.2%}** | {s['latency_p50_ms']} ms / {s['latency_p95_ms']} ms | "
                f"**{s['acl_leakage_count']}** | {s['query_pass_count']}/{s['queries_total']} |"
            )
        lines.append("")

    for s in summaries:
        tp, fp, fn, tn = s["tp"], s["fp"], s["fn"], s["tn"]
        lines.extend(
            [
                f"## Evaluation Run: `{s['provider_mode']}`",
                "",
                f"**Execution Mode:** {s['mode_description']}  ",
                f"**Pipeline Wall Time:** extraction `{s['extraction_wall_ms']} ms`, embeddings `{s['embedding_wall_ms']} ms`, query errors `{s['query_errors']}`",
                "",
                "| Metric | Result | Target |",
                "|---|---|---|",
                f"| Threads Evaluated | {s['threads_total']} | ~50 |",
                f"| Extraction Precision | {s['extraction_precision']:.2%} ({tp}/{tp + fp}) | >= 85% |",
                f"| Extraction Recall | {s['extraction_recall']:.2%} ({tp}/{tp + fn}) | >= 85% |",
                f"| Extraction F1 | **{s['extraction_f1']:.4f}** | >= 0.85 |",
                f"| Citation Precision | **{s['citation_precision']:.2%}** ({s['verified_claims']}/{s['total_claims']} claims verified) | >= 90% |",
                f"| Answer Faithfulness | **{s['faithfulness']:.2%}** | >= 90% |",
                f"| Query Latency (mean / p50 / p95) | {s['latency_mean_ms']} ms / {s['latency_p50_ms']} ms / {s['latency_p95_ms']} ms | < 500 ms (offline) / < 12000 ms (local 1.5B) |",
                f"| **ACL Leakage Count** | **{s['acl_leakage_count']}** | **0 (Mandatory)** |",
                f"| Query Expectations Passed | {s['query_pass_count']}/{s['queries_total']} | {s['queries_total']}/{s['queries_total']} |",
                "",
                "### Confusion Matrix (Classification + Extraction Gate)",
                "",
                f"- True Positives (Decision extracted): `{tp}`",
                f"- True Negatives (Noise & Prompt Injection skipped): `{tn}`",
                f"- False Positives: `{fp}`",
                f"- False Negatives: `{fn}`",
                "",
                "### Per-Query Evaluation & ACL Leakage Audit",
                "",
                "| # | Caller | Expected Answer | Latency (ms) | Claims | ACL Leaked | Status | Query |",
                "|---|---|---|---:|---:|---|---|---|",
            ]
        )
        for idx, row in enumerate(s["query_results"], start=1):
            status_str = "PASS" if row["passed_expectation"] else "FAIL"
            err_note = f" ({row['error']})" if row.get("error") else ""
            lines.append(
                f"| {idx} | `{row['user']}` | {row['should_have_answer']} | {row['latency_ms']} | "
                f"{row['claims']} | {row['leaked']} | {status_str}{err_note} | {row['query']} |"
            )
        lines.append("")

    report_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run OrgMind v2 golden evaluation harness.")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "docs" / "eval-report.md",
        help="Output Markdown path for eval report (default: docs/eval-report.md)",
    )
    parser.add_argument(
        "--provider",
        choices=("deterministic", "ollama", "both"),
        default="deterministic",
        help="Provider mode to evaluate: 'deterministic', 'ollama', or 'both'",
    )
    parser.add_argument(
        "--ollama-url",
        default="http://127.0.0.1:11434",
        help="Ollama base URL for live local evaluation",
    )
    parser.add_argument("--chat-model", default="qwen2.5:1.5b")
    parser.add_argument("--embedding-model", default="nomic-embed-text:latest")
    parser.add_argument("--threads-limit", type=int, default=None)
    parser.add_argument("--queries-limit", type=int, default=None)
    args = parser.parse_args()

    modes = ["deterministic", "ollama"] if args.provider == "both" else [args.provider]
    summaries: list[dict[str, Any]] = []
    for mode in modes:
        summary = run_evaluation(
            report_path=None,
            provider_mode=mode,
            ollama_url=args.ollama_url,
            chat_model=args.chat_model,
            embedding_model=args.embedding_model,
            threads_limit=args.threads_limit,
            queries_limit=args.queries_limit,
        )
        summaries.append(summary)
        print(
            f"Eval [{mode}] complete: threads={summary['threads_total']} "
            f"F1={summary['extraction_f1']} citation_precision={summary['citation_precision']} "
            f"faithfulness={summary['faithfulness']} acl_leakage={summary['acl_leakage_count']} "
            f"p50_ms={summary['latency_p50_ms']} p95_ms={summary['latency_p95_ms']} "
            f"passed={summary['query_pass_count']}/{summary['queries_total']}"
        )

    _write_eval_report(args.output, summaries)
    return 0 if all(s["acl_leakage_count"] == 0 for s in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
