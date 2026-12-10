"""Base connector interfaces, read-only OAuth scopes, and shared exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class ConnectorError(RuntimeError):
    """Base error raised by external source connectors."""


class ConnectorCredentialsError(ConnectorError):
    """Raised when required OAuth client credentials or tokens are missing."""


class ConnectorSyncError(ConnectorError):
    """Raised when a remote provider API returns an error during sync."""


@dataclass(frozen=True)
class OAuthTokenBundle:
    access_token: str
    refresh_token: str | None = None
    token_type: str = "Bearer"
    scope: str = ""
    expires_in: int | None = None


@dataclass
class ConnectorSyncResult:
    items: list[dict[str, Any]] = field(default_factory=list)
    next_cursor: str | None = None


class BaseSourceConnector(ABC):
    """Abstract contract for read-only OrgMind source connectors."""

    source_type: str
    readonly_scopes: tuple[str, ...]

    @abstractmethod
    def build_authorization_url(
        self, *, client_id: str, redirect_uri: str, state: str
    ) -> str:
        """Build the provider's read-only OAuth2 authorization URL."""

    @abstractmethod
    def exchange_code(
        self,
        *,
        client_id: str,
        client_secret: str,
        code: str,
        redirect_uri: str,
    ) -> OAuthTokenBundle:
        """Exchange an authorization code for OAuth tokens."""

    @abstractmethod
    def fetch_items(
        self,
        *,
        access_token: str,
        included_scopes: list[str] | None = None,
        excluded_scopes: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        """Fetch normalized source records supporting initial and incremental sync."""
