"""Slack read-only connector (OAuth v2 + Conversations API)."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx

from connectors.base import (
    BaseSourceConnector,
    ConnectorCredentialsError,
    ConnectorSyncError,
    ConnectorSyncResult,
    OAuthTokenBundle,
)


class SlackConnector(BaseSourceConnector):
    source_type = "slack"
    readonly_scopes = ("channels:history", "channels:read", "users:read")
    AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
    TOKEN_URL = "https://slack.com/api/oauth.v2.access"
    API_BASE = "https://slack.com/api"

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
            token_type=data.get("token_type", "bearer"),
            scope=data.get("scope", ",".join(self.readonly_scopes)),
        )

    def fetch_items(
        self,
        *,
        access_token: str,
        included_scopes: list[str] | None = None,
        excluded_scopes: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        if not access_token:
            raise ConnectorCredentialsError("Missing Slack OAuth access token")

        headers = {"Authorization": f"Bearer {access_token}"}
        included = {c.lstrip("#").lower() for c in (included_scopes or []) if c}
        excluded = {c.lstrip("#").lower() for c in (excluded_scopes or []) if c}

        items: list[dict] = []
        latest_ts: float = float(cursor) if cursor else 0.0

        with httpx.Client(base_url=self.API_BASE, headers=headers, timeout=20.0) as client:
            channels_resp = client.get(
                "/conversations.list",
                params={"types": "public_channel", "exclude_archived": "true", "limit": 200},
            )
            channels_resp.raise_for_status()
            channels_payload = channels_resp.json()
            if not channels_payload.get("ok"):
                raise ConnectorSyncError(
                    f"Slack conversations.list failed: {channels_payload.get('error', 'unknown')}"
                )

            for ch in channels_payload.get("channels", []):
                ch_name = str(ch.get("name", "")).lower()
                ch_id = str(ch.get("id", ""))
                if not ch_id or ch_name in excluded:
                    continue
                if included and ch_name not in included and ch_id.lower() not in included:
                    continue

                hist_params: dict[str, str | int] = {"channel": ch_id, "limit": 100}
                if cursor:
                    hist_params["oldest"] = cursor

                hist_resp = client.get("/conversations.history", params=hist_params)
                hist_resp.raise_for_status()
                hist_payload = hist_resp.json()
                if not hist_payload.get("ok"):
                    raise ConnectorSyncError(
                        f"Slack conversations.history failed for #{ch_name}: "
                        f"{hist_payload.get('error', 'unknown')}"
                    )

                for msg in hist_payload.get("messages", []):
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

                    items.append(
                        {
                            "source": "slack",
                            "source_id": f"{ch_id}/{ts}",
                            "author": msg.get("user") or msg.get("username"),
                            "channel_or_subject": f"#{ch_name}" if ch_name else ch_id,
                            "access_scope": ["workspace:public", f"channel:#{ch_name}"],
                            "raw_text": text,
                            "source_timestamp": source_dt,
                            "source_metadata": {
                                "channel_id": ch_id,
                                "channel": f"#{ch_name}",
                                "thread_ts": msg.get("thread_ts"),
                            },
                        }
                    )

        next_cursor = f"{latest_ts:.6f}" if latest_ts > 0 else cursor
        return ConnectorSyncResult(items=items, next_cursor=next_cursor)
