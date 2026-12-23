"""Slack read-only connector (Bot token / single workspace install, channels, backfill, webhook)."""

from __future__ import annotations

import hashlib
import hmac
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from connectors.base import (
    BaseSourceConnector,
    ConnectorCredentialsError,
    ConnectorSyncError,
    ConnectorSyncResult,
    OAuthTokenBundle,
)


@dataclass(frozen=True)
class SlackChannel:
    id: str
    name: str
    is_private: bool = False
    num_members: int = 0
    topic: str = ""


class BaseSlackClient(ABC):
    """Abstract Slack Web API client for workspace-scoped operations and tests."""

    @abstractmethod
    def list_channels(
        self, bot_token: str, *, exclude_private: bool = True
    ) -> list[SlackChannel]:
        """List workspace Slack channels."""

    @abstractmethod
    def fetch_messages(
        self,
        bot_token: str,
        *,
        channel_id: str,
        oldest: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch conversation history messages for a channel."""

    @abstractmethod
    def get_channel_members(self, bot_token: str, *, channel_id: str) -> list[str]:
        """Fetch Slack user IDs belonging to a channel."""

    @abstractmethod
    def revoke_token(self, bot_token: str) -> None:
        """Revoke the workspace Slack bot token."""


class HttpxSlackClient(BaseSlackClient):
    """Live Slack Web API client using httpx with cursor pagination and 429 retry."""

    API_BASE = "https://slack.com/api"
    MAX_PAGES = 20
    MAX_RETRIES = 3

    def _get_with_retry(
        self,
        client: httpx.Client,
        path: str,
        *,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        for attempt in range(self.MAX_RETRIES + 1):
            resp = client.get(path, params=params)
            if resp.status_code == 429 and attempt < self.MAX_RETRIES:
                retry_after = float(resp.headers.get("Retry-After") or "1")
                time.sleep(min(max(retry_after, 0.1), 5.0))
                continue
            resp.raise_for_status()
            return dict(resp.json())
        raise ConnectorSyncError(f"Slack API rate-limited repeatedly on {path}")

    def list_channels(
        self, bot_token: str, *, exclude_private: bool = True
    ) -> list[SlackChannel]:
        types_param = "public_channel" if exclude_private else "public_channel,private_channel"
        channels: list[SlackChannel] = []
        cursor: str | None = None
        with httpx.Client(
            base_url=self.API_BASE,
            headers={"Authorization": f"Bearer {bot_token}"},
            timeout=20.0,
        ) as client:
            for _ in range(self.MAX_PAGES):
                params: dict[str, Any] = {
                    "types": types_param,
                    "exclude_archived": "true",
                    "limit": 200,
                }
                if cursor:
                    params["cursor"] = cursor
                payload = self._get_with_retry(client, "/conversations.list", params=params)
                if not payload.get("ok"):
                    raise ConnectorSyncError(
                        f"Slack conversations.list failed: {payload.get('error', 'unknown')}"
                    )
                for ch in payload.get("channels", []):
                    if ch.get("id"):
                        channels.append(
                            SlackChannel(
                                id=str(ch.get("id", "")),
                                name=str(ch.get("name", "")),
                                is_private=bool(ch.get("is_private", False)),
                                num_members=int(ch.get("num_members") or 0),
                                topic=str((ch.get("topic") or {}).get("value") or ""),
                            )
                        )
                cursor = str((payload.get("response_metadata") or {}).get("next_cursor") or "").strip() or None
                if not cursor:
                    break
        return channels

    def fetch_messages(
        self,
        bot_token: str,
        *,
        channel_id: str,
        oldest: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        cursor: str | None = None
        with httpx.Client(
            base_url=self.API_BASE,
            headers={"Authorization": f"Bearer {bot_token}"},
            timeout=20.0,
        ) as client:
            for _ in range(self.MAX_PAGES):
                params: dict[str, Any] = {"channel": channel_id, "limit": min(limit, 200)}
                if oldest:
                    params["oldest"] = oldest
                if cursor:
                    params["cursor"] = cursor
                payload = self._get_with_retry(client, "/conversations.history", params=params)
                if not payload.get("ok"):
                    raise ConnectorSyncError(
                        f"Slack conversations.history failed for {channel_id}: "
                        f"{payload.get('error', 'unknown')}"
                    )
                batch = list(payload.get("messages", []))
                collected.extend(batch)
                if len(collected) >= limit:
                    break
                cursor = str((payload.get("response_metadata") or {}).get("next_cursor") or "").strip() or None
                if not cursor:
                    break
        return collected[:limit]

    def get_channel_members(self, bot_token: str, *, channel_id: str) -> list[str]:
        members: list[str] = []
        cursor: str | None = None
        with httpx.Client(
            base_url=self.API_BASE,
            headers={"Authorization": f"Bearer {bot_token}"},
            timeout=15.0,
        ) as client:
            for _ in range(self.MAX_PAGES):
                params: dict[str, Any] = {"channel": channel_id, "limit": 200}
                if cursor:
                    params["cursor"] = cursor
                resp = client.get("/conversations.members", params=params)
                if resp.status_code == 429:
                    time.sleep(min(max(float(resp.headers.get("Retry-After") or "1"), 0.1), 5.0))
                    resp = client.get("/conversations.members", params=params)
                if resp.status_code >= 400:
                    return members
                payload = resp.json()
                if not payload.get("ok"):
                    return members
                members.extend(str(uid) for uid in payload.get("members", []) if uid)
                cursor = str((payload.get("response_metadata") or {}).get("next_cursor") or "").strip() or None
                if not cursor:
                    break
        return members

    def revoke_token(self, bot_token: str) -> None:
        if not bot_token:
            return
        try:
            with httpx.Client(
                base_url=self.API_BASE,
                headers={"Authorization": f"Bearer {bot_token}"},
                timeout=10.0,
            ) as client:
                client.post("/auth.revoke")
        except httpx.HTTPError:
            return


@dataclass
class FakeSlackClient(BaseSlackClient):
    """Deterministic fake Slack client for isolated unit/integration tests."""

    channels: list[SlackChannel] = field(default_factory=list)
    messages_by_channel: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    members_by_channel: dict[str, list[str]] = field(default_factory=dict)
    revoked_tokens: list[str] = field(default_factory=list)

    def list_channels(
        self, bot_token: str, *, exclude_private: bool = True
    ) -> list[SlackChannel]:
        if not bot_token:
            raise ConnectorCredentialsError("Missing Slack bot token")
        if exclude_private:
            return [ch for ch in self.channels if not ch.is_private]
        return list(self.channels)

    def fetch_messages(
        self,
        bot_token: str,
        *,
        channel_id: str,
        oldest: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if not bot_token:
            raise ConnectorCredentialsError("Missing Slack bot token")
        msgs = list(self.messages_by_channel.get(channel_id, []))
        if oldest:
            try:
                cutoff = float(oldest)
                msgs = [m for m in msgs if float(m.get("ts") or 0.0) > cutoff]
            except ValueError:
                pass
        return msgs[:limit]

    def get_channel_members(self, bot_token: str, *, channel_id: str) -> list[str]:
        return list(self.members_by_channel.get(channel_id, []))

    def revoke_token(self, bot_token: str) -> None:
        if bot_token:
            self.revoked_tokens.append(bot_token)


def verify_slack_signature(
    *,
    signing_secret: str,
    timestamp: str | None,
    signature: str | None,
    raw_body: bytes,
    max_age_seconds: int = 300,
    now_ts: float | None = None,
) -> bool:
    """Verify Slack Events API HMAC-SHA256 `X-Slack-Signature` header."""
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        req_ts = int(timestamp)
    except ValueError:
        return False
    current_ts = now_ts if now_ts is not None else time.time()
    if abs(current_ts - req_ts) > max_age_seconds:
        return False
    basestring = b"v0:" + timestamp.encode("utf-8") + b":" + raw_body
    digest = hmac.new(
        signing_secret.encode("utf-8"),
        basestring,
        hashlib.sha256,
    ).hexdigest()
    expected = f"v0={digest}"
    return hmac.compare_digest(expected, signature.strip())


class SlackConnector(BaseSourceConnector):
    source_type = "slack"
    readonly_scopes = (
        "channels:history",
        "channels:read",
        "groups:history",
        "groups:read",
        "users:read",
        "users:read.email",
    )
    AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
    TOKEN_URL = "https://slack.com/api/oauth.v2.access"
    API_BASE = "https://slack.com/api"

    def __init__(self, client: BaseSlackClient | None = None) -> None:
        self._client = client or HttpxSlackClient()

    def build_authorization_url(
        self, *, client_id: str, redirect_uri: str, state: str
    ) -> str:
        if not client_id:
            raise ConnectorCredentialsError(
                "Missing SLACK_CLIENT_ID. Set SLACK_CLIENT_ID and SLACK_CLIENT_SECRET in .env "
                "(see .env.example)."
            )
        query = urlencode(
            {
                "client_id": client_id,
                "scope": ",".join(self.readonly_scopes),
                "redirect_uri": redirect_uri,
                "state": state,
            }
        )
        return f"{self.AUTHORIZE_URL}?{query}"

    def exchange_code(
        self,
        *,
        client_id: str,
        client_secret: str,
        code: str,
        redirect_uri: str,
    ) -> OAuthTokenBundle:
        if not client_id or not client_secret:
            raise ConnectorCredentialsError(
                "Missing SLACK_CLIENT_ID or SLACK_CLIENT_SECRET in .env (see .env.example)."
            )
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                self.TOKEN_URL,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            raise ConnectorSyncError(f"Slack OAuth error: {data.get('error', 'unknown_error')}")
        authed_user = data.get("authed_user") or {}
        access_token = data.get("access_token") or authed_user.get("access_token")
        if not access_token:
            raise ConnectorSyncError("Slack OAuth response did not include an access_token")
        return OAuthTokenBundle(
            access_token=access_token,
            refresh_token=data.get("refresh_token"),
            token_type=data.get("token_type", "bot"),
            scope=data.get("scope", ",".join(self.readonly_scopes)),
        )

    def list_channels(
        self, *, access_token: str, exclude_private: bool = False
    ) -> list[SlackChannel]:
        if not access_token:
            raise ConnectorCredentialsError("Missing Slack bot token")
        return self._client.list_channels(access_token, exclude_private=exclude_private)

    def revoke_token(self, *, access_token: str) -> None:
        self._client.revoke_token(access_token)

    def fetch_items(
        self,
        *,
        access_token: str,
        included_scopes: list[str] | None = None,
        excluded_scopes: list[str] | None = None,
        cursor: str | None = None,
        exclude_private: bool = True,
    ) -> ConnectorSyncResult:
        if not access_token:
            raise ConnectorCredentialsError("Missing Slack OAuth access token")

        included = {c.lstrip("#").lower() for c in (included_scopes or []) if c}
        excluded = {c.lstrip("#").lower() for c in (excluded_scopes or []) if c}

        channels = self._client.list_channels(access_token, exclude_private=exclude_private)
        items: list[dict[str, Any]] = []
        latest_ts: float = float(cursor) if cursor else 0.0

        for ch in channels:
            ch_name = ch.name.lower()
            ch_id = ch.id
            if not ch_id or (exclude_private and ch.is_private):
                continue
            if ch_name in excluded or ch_id.lower() in excluded:
                continue
            if included and ch_name not in included and ch_id.lower() not in included:
                continue

            member_ids: list[str] = []
            if ch.is_private:
                member_ids = self._client.get_channel_members(access_token, channel_id=ch_id)

            messages = self._client.fetch_messages(
                access_token, channel_id=ch_id, oldest=cursor, limit=100
            )
            for msg in messages:
                text = (msg.get("text") or "").strip()
                ts = str(msg.get("ts") or "")
                if not text or not ts:
                    continue
                try:
                    ts_float = float(ts)
                    latest_ts = max(latest_ts, ts_float)
                    source_dt = datetime.fromtimestamp(ts_float, tz=UTC)
                except ValueError:
                    source_dt = None

                if ch.is_private:
                    scope_list = [f"channel_id:{ch_id}", *[f"slack_user:{uid}" for uid in member_ids]]
                    acl_object = {
                        "visibility": "restricted",
                        "person_ids": list(member_ids),
                        "group_ids": [],
                    }
                else:
                    scope_list = ["workspace:public", f"channel:#{ch_name}"]
                    acl_object = {"visibility": "org", "person_ids": [], "group_ids": []}

                items.append(
                    {
                        "source": "slack",
                        "source_id": f"{ch_id}/{ts}",
                        "author": msg.get("user") or msg.get("username"),
                        "channel_or_subject": f"#{ch_name}" if ch_name else ch_id,
                        "access_scope": scope_list,
                        "raw_text": text,
                        "source_timestamp": source_dt,
                        "source_metadata": {
                            "channel_id": ch_id,
                            "channel": f"#{ch_name}" if ch_name else ch_id,
                            "is_private": ch.is_private,
                            "channel_members": member_ids,
                            "acl": acl_object,
                            "thread_ts": msg.get("thread_ts"),
                        },
                    }
                )

        next_cursor = f"{latest_ts:.6f}" if latest_ts > 0 else cursor
        return ConnectorSyncResult(items=items, next_cursor=next_cursor)
