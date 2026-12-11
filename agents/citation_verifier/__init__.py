"""Citation Verifier Agent package for OrgMind Phase 4."""

from agents.citation_verifier.citation_verifier import CitationVerifierAgent
from agents.citation_verifier.config import CitationVerifierConfig
from agents.citation_verifier.provider import (
    AnthropicSemanticVerifierProvider,
    BaseSemanticVerifierProvider,
    CitationVerifierCredentialsError,
    CitationVerifierOutputError,
    CitationVerifierProviderError,
    DeterministicTestSemanticVerifierProvider,
    OllamaSemanticVerifierProvider,
)
from agents.citation_verifier.schemas import (
    AnswerVerificationResult,
    ClaimVerificationInput,
    ClaimVerificationResult,
    ClaimVerificationStatus,
    OverallVerificationStatus,
    SemanticEntailmentLabel,
    SourceRecordSnapshot,
    VerificationSummary,
)
from agents.citation_verifier.verification import verify_claim_structure_and_quote

__all__ = [
    "AnswerVerificationResult",
    "AnthropicSemanticVerifierProvider",
    "BaseSemanticVerifierProvider",
    "CitationVerifierAgent",
    "CitationVerifierConfig",
    "CitationVerifierCredentialsError",
    "CitationVerifierOutputError",
    "CitationVerifierProviderError",
    "ClaimVerificationInput",
    "ClaimVerificationResult",
    "ClaimVerificationStatus",
    "DeterministicTestSemanticVerifierProvider",
    "OllamaSemanticVerifierProvider",
    "OverallVerificationStatus",
    "SemanticEntailmentLabel",
    "SourceRecordSnapshot",
    "VerificationSummary",
    "verify_claim_structure_and_quote",
]
