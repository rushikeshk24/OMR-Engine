from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "OrgMind"
    app_env: str = "development"
    debug: bool = False

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    app_base_url: str = "http://localhost:5173"

    # Invite / Notification Email
    email_provider: str = "console"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_email: str = "noreply@orgmind.local"
    smtp_use_tls: bool = True

    # PostgreSQL
    database_url: str = Field(
        default="postgresql+psycopg://orgmind:orgmind_dev_password@localhost:5432/orgmind"
    )

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "orgmind_dev_password"

    # ChromaDB
    chroma_host: str = "localhost"
    chroma_port: int = 8001
    chroma_collection: str = "org_chunks"
    chroma_collection_version: str = "v1"

    # Security (override via env in staging/production)
    jwt_secret_key: str = "dev-only-insecure-secret-change-in-production-32b"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60
    token_encryption_key: str = ""
    rate_limit_enabled: bool = True
    auth_rate_limit_requests: int = 20
    auth_rate_limit_window_seconds: int = 60
    invite_rate_limit_requests: int = 20
    invite_rate_limit_window_seconds: int = 60
    ai_test_rate_limit_requests: int = 10
    ai_test_rate_limit_window_seconds: int = 60

    # OAuth & Org Connectors (read-only scopes)
    oauth_redirect_base_url: str = "http://localhost:8000"
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_bot_token: str = ""
    slack_signing_secret: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_service_account_json: str = ""
    google_service_account_file: str = ""
    google_delegated_subject: str = ""

    # Classifier Agent
    classifier_relevance_threshold: float = 0.55
    classifier_version: str = "1.0.0"

    # Ollama (local LLM & Embeddings)
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen2.5:1.5b"
    ollama_embedding_model: str = "nomic-embed-text:latest"
    ollama_embedding_dimensions: int = 768
    ollama_timeout_seconds: float = 60.0

    # Extractor Agent (Ollama local default; optional hosted providers)
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    extractor_provider: str = "ollama"
    extractor_model: str = "qwen2.5:1.5b"
    extractor_version: str = "1.0.0"
    extractor_max_retries: int = 3

    # Reasoning Linker Agent
    linker_version: str = "1.0.0"
    linker_duplicate_threshold: float = 0.72
    linker_uncertain_threshold: float = 0.45
    linker_related_threshold: float = 0.30
    linker_time_window_days: int = 21
    linker_low_confidence_threshold: float = 0.65

    # Graph Builder Agent
    graph_builder_version: str = "1.0.0"
    graph_builder_max_retries: int = 3

    # Embedder Agent (Ollama local default; 768d versioned Chroma collection)
    embedding_provider: str = "ollama"
    embedding_model: str = "nomic-embed-text:latest"
    embedding_dimensions: int = 768
    openai_api_key: str = ""
    voyage_api_key: str = ""
    embedder_version: str = "1.0.0"
    embedder_chunk_target_tokens: int = 400
    embedder_chunk_overlap_tokens: int = 60
    embedder_max_retries: int = 3

    # LangGraph Orchestrator
    orchestrator_version: str = "1.0.0"
    orchestrator_max_stage_retries: int = 3
    orchestrator_retry_base_delay_seconds: float = 0.25

    # Query Intent Router (Phase 4 / Phase 14 Ollama default)
    query_router_provider: str = "ollama"
    query_router_model: str = "qwen2.5:1.5b"
    query_router_version: str = "1.0.0"
    query_router_confidence_threshold: float = 0.55
    query_router_allow_rule_fallback: bool = False
    query_router_max_retries: int = 3

    # GraphRAG Retrieval & Answer Synthesis (Phase 4)
    retrieval_vector_top_k: int = 8
    retrieval_similarity_threshold: float = 0.0
    retrieval_max_context_tokens: int = 2400
    answer_provider: str = "ollama"
    answer_model: str = "qwen2.5:1.5b"
    answer_max_retries: int = 3

    # Citation Verifier Agent (Phase 4 / Phase 14 Ollama default)
    citation_verifier_provider: str = "ollama"
    citation_verifier_model: str = "qwen2.5:1.5b"
    citation_verifier_version: str = "1.0.0"
    citation_verifier_support_threshold: float = 0.70
    citation_verifier_partial_threshold: float = 0.45
    citation_verifier_max_retries: int = 3

    # Impact Analysis Agent (Phase 4)
    impact_default_depth: int = 2
    impact_max_depth: int = 5
    impact_high_risk_threshold: float = 0.70
    impact_medium_risk_threshold: float = 0.35
    impact_hop_decay_factor: float = 0.65

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
