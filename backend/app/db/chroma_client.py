from functools import lru_cache
from typing import Any

import chromadb

from app.core.config import get_settings

# Required metadata fields per spec.md §6.2
CHROMA_COLLECTION_METADATA = {
    "description": "OrgMind semantic decision and source chunks",
    "hnsw:space": "cosine",
}


@lru_cache
def get_chroma_client() -> Any:
    """Create a ChromaDB HTTP client pointing at the configured Chroma service."""
    settings = get_settings()
    return chromadb.HttpClient(
        host=settings.chroma_host,
        port=settings.chroma_port,
    )


def get_or_create_org_chunks_collection(client: Any | None = None) -> Any:
    """Return the `org_chunks` vector collection defined in spec.md §6.2."""
    settings = get_settings()
    target = client or get_chroma_client()
    return target.get_or_create_collection(
        name=settings.chroma_collection,
        metadata=CHROMA_COLLECTION_METADATA,
    )


def check_chroma_health() -> tuple[bool, str | None]:
    """Check ChromaDB server heartbeat."""
    try:
        client = get_chroma_client()
        client.heartbeat()
        return True, None
    except Exception as exc:
        return False, str(exc)
