"""Base connector interfaces, read-only OAuth scopes, and shared exceptions."""

from __future__ import annotations

import ipaddress
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse


class ConnectorError(RuntimeError):
    """Base error raised by external source connectors."""


class ConnectorCredentialsError(ConnectorError):
    """Raised when required OAuth client credentials or tokens are missing."""


class ConnectorSecurityError(ConnectorCredentialsError):
    """Raised when a connector receives an unsafe or disallowed external URL (SSRF protection)."""


_BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal"}


def validate_external_url(
    url: str,
    *,
    allowed_hosts: set[str] | None = None,
    require_https: bool = True,
) -> str:
    """Validate an outbound connector URL against SSRF, metadata, and private-network targets."""
    raw = url.strip()
    if not raw:
        raise ConnectorSecurityError("External URL must not be empty")
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if require_https and scheme != "https":
        raise ConnectorSecurityError(f"Disallowed URL scheme '{scheme}': HTTPS is required")
    if not require_https and scheme not in {"http", "https"}:
        raise ConnectorSecurityError(f"Disallowed URL scheme '{scheme}'")
    if parsed.username or parsed.password:
        raise ConnectorSecurityError("Credentials embedded in URL are not permitted")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ConnectorSecurityError("External URL is missing a hostname")
    if host in _BLOCKED_HOSTNAMES or host.endswith((".internal", ".local", ".localhost")):
        raise ConnectorSecurityError(f"Disallowed internal/metadata host '{host}'")

    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        raise ConnectorSecurityError(f"Disallowed private or reserved IP address '{host}'")

    if allowed_hosts is not None:
        normalized_allowlist = {h.strip().lower() for h in allowed_hosts if h.strip()}
        if host not in normalized_allowlist:
            raise ConnectorSecurityError(f"Host '{host}' is not in the approved connector allowlist")

    return raw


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
