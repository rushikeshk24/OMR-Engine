import re
from functools import lru_cache
from typing import Any

import chromadb

from app.core.config import Settings, get_settings

# Required metadata fields per spec.md §6.2
CHROMA_COLLECTION_METADATA = {
    "description": "OrgMind semantic decision and source chunks",
    "hnsw:space": "cosine",
}


def resolve_embedding_target(settings: Settings | None = None) -> tuple[str, str, int]:
    """Return active `(provider_name, model_name, dimensions)` with safe Ollama defaults."""
    cfg = settings or get_settings()
    provider = cfg.embedding_provider.strip().lower()
    if provider == "ollama":
        raw_model = cfg.embedding_model.strip()
        used_fallback = (
            not raw_model
            or raw_model.startswith("text-embedding-")
            or raw_model.startswith("voyage-")
        )
        model = cfg.ollama_embedding_model.strip() if used_fallback else raw_model
        dims = (
            cfg.ollama_embedding_dimensions
            if (used_fallback and cfg.embedding_dimensions == 1536)
            else cfg.embedding_dimensions
        )
        return provider, model, dims
    return provider, cfg.embedding_model.strip(), cfg.embedding_dimensions


def _slugify_segment(value: str, fallback: str = "model") -> str:
    cleaned = value.strip().lower()
    if cleaned.endswith(":latest"):
        cleaned = cleaned[: -len(":latest")]
    slug = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    return slug or fallback


def resolve_chroma_collection_name(
    settings: Settings | None = None,
    *,
    provider_name: str | None = None,
    model_name: str | None = None,
    dimensions: int | None = None,
) -> str:
    """Resolve Chroma collection name, isolating non-1536d vectors into a versioned collection.

    Legacy OpenAI 1536d uses `org_chunks`. Switching to a local model such as
    `nomic-embed-text:latest` (768d) routes to a separate versioned collection
    (e.g. `org_chunks_v1_ollama_nomic_embed_text_768d`) so vectors of different
    dimensions never collide in the same HNSW index.
    """
    cfg = settings or get_settings()
    base = cfg.chroma_collection.strip() or "org_chunks"
    if base != "org_chunks":
        return base

    default_prov, default_model, default_dims = resolve_embedding_target(cfg)
    prov = (provider_name or default_prov).strip().lower()
    model = (model_name or default_model).strip()
    dims = dimensions if dimensions is not None else default_dims

    if prov == "openai" and dims == 1536:
        return "org_chunks"

    ver = _slugify_segment(cfg.chroma_collection_version, "v1")
    prov_slug = _slugify_segment(prov, "emb")
    model_slug = _slugify_segment(model, "model")[:24].rstrip("_")
    name = f"{base}_{ver}_{prov_slug}_{model_slug}_{dims}d"
    return name[:63].rstrip("_")


@lru_cache
def get_chroma_client() -> Any:
    """Create a ChromaDB HTTP client pointing at the configured Chroma service."""
    settings = get_settings()
    return chromadb.HttpClient(
        host=settings.chroma_host,
        port=settings.chroma_port,
    )


def get_or_create_org_chunks_collection(
    client: Any | None = None,
    *,
    collection_name: str | None = None,
    provider_name: str | None = None,
    model_name: str | None = None,
    dimensions: int | None = None,
) -> Any:
    """Return the active ChromaDB vector collection, isolating non-1536d collections safely."""
    settings = get_settings()
    target = client or get_chroma_client()
    default_prov, default_model, default_dims = resolve_embedding_target(settings)
    prov = (provider_name or default_prov).strip().lower()
    model = (model_name or default_model).strip()
    dims = dimensions if dimensions is not None else default_dims
    resolved_name = collection_name or resolve_chroma_collection_name(
        settings,
        provider_name=prov,
        model_name=model,
        dimensions=dims,
    )
    if resolved_name == "org_chunks":
        metadata = CHROMA_COLLECTION_METADATA
    else:
        metadata = {
            **CHROMA_COLLECTION_METADATA,
            "collection_version": settings.chroma_collection_version,
            "embedding_provider": prov,
            "embedding_model": model,
            "embedding_dimensions": dims,
        }
    return target.get_or_create_collection(
        name=resolved_name,
        metadata=metadata,
    )


def check_chroma_health() -> tuple[bool, str | None]:
    """Check ChromaDB server heartbeat."""
    try:
        client = get_chroma_client()
        client.heartbeat()
        return True, None
    except Exception as exc:
        return False, str(exc)

