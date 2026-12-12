"""Gmail read-only connector (Google OAuth2 + Gmail History/Messages API)."""

from __future__ import annotations

import base64
from datetime import UTC
from email.utils import getaddresses, parsedate_to_datetime
from urllib.parse import urlencode

import httpx

from connectors.base import (
    BaseSourceConnector,
    ConnectorCredentialsError,
    ConnectorSyncError,
    ConnectorSyncResult,
    OAuthTokenBundle,
)


def _decode_b64url(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="replace")


def _extract_body(payload: dict) -> str:
    if payload.get("body", {}).get("data"):
        return _decode_b64url(payload["body"]["data"])
    for part in payload.get("parts") or []:
        mime = part.get("mimeType", "")
        if mime == "text/plain" and part.get("body", {}).get("data"):
            return _decode_b64url(part["body"]["data"])
        nested = _extract_body(part)
        if nested:
            return nested
    return ""


class GmailConnector(BaseSourceConnector):
    source_type = "gmail"
    readonly_scopes = ("https://www.googleapis.com/auth/gmail.readonly",)
    AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    API_BASE = "https://gmail.googleapis.com/gmail/v1"

    def build_authorization_url(
        self, *, client_id: str, redirect_uri: str, state: str
    ) -> str:
        if not client_id:
            raise ConnectorCredentialsError(
                "Missing GOOGLE_CLIENT_ID. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env "
                "(see .env.example)."
            )
        query = urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(self.readonly_scopes),
                "access_type": "offline",
                "prompt": "consent",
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
                "Missing GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET in .env (see .env.example)."
            )
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                self.TOKEN_URL,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
        if resp.status_code >= 400:
            raise ConnectorSyncError(f"Google OAuth token exchange failed ({resp.status_code})")
        data = resp.json()
        access_token = data.get("access_token")
        if not access_token:
            raise ConnectorSyncError("Google OAuth response did not include an access_token")
        return OAuthTokenBundle(
            access_token=access_token,
            refresh_token=data.get("refresh_token"),
            token_type=data.get("token_type", "Bearer"),
            scope=data.get("scope", " ".join(self.readonly_scopes)),
            expires_in=data.get("expires_in"),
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
            raise ConnectorCredentialsError("Missing Gmail OAuth access token")

        headers = {"Authorization": f"Bearer {access_token}"}
        message_ids: list[str] = []
        next_cursor = cursor

        with httpx.Client(base_url=self.API_BASE, headers=headers, timeout=20.0) as client:
            if cursor:
                hist_resp = client.get(
                    "/users/me/history",
                    params={"startHistoryId": cursor, "historyTypes": "messageAdded"},
                )
                if hist_resp.status_code == 404:
                    # History ID expired; fall back to list
                    cursor = None
                else:
                    hist_resp.raise_for_status()
                    hist_data = hist_resp.json()
                    next_cursor = str(hist_data.get("historyId") or cursor)
                    for entry in hist_data.get("history", []):
                        for added in entry.get("messagesAdded", []):
                            msg_id = (added.get("message") or {}).get("id")
                            if msg_id:
                                message_ids.append(msg_id)

            if not cursor:
                params: dict[str, str | int] = {"maxResults": 50}
                if included_scopes:
                    params["labelIds"] = ",".join(included_scopes)
                list_resp = client.get("/users/me/messages", params=params)
                list_resp.raise_for_status()
                list_data = list_resp.json()
                message_ids = [m["id"] for m in list_data.get("messages", []) if m.get("id")]

                profile_resp = client.get("/users/me/profile")
                if profile_resp.status_code == 200:
                    next_cursor = str(profile_resp.json().get("historyId") or next_cursor or "")

            included = {lbl.lower() for lbl in (included_scopes or []) if lbl}
            excluded = {lbl.lower() for lbl in (excluded_scopes or []) if lbl}
            items: list[dict] = []
            for msg_id in dict.fromkeys(message_ids):
                detail_resp = client.get(f"/users/me/messages/{msg_id}", params={"format": "full"})
                detail_resp.raise_for_status()
                msg = detail_resp.json()
                labels = [str(lbl) for lbl in msg.get("labelIds", [])]
                lower_labels = {lbl.lower() for lbl in labels}
                if "DRAFT" in labels or any(lbl in excluded for lbl in lower_labels):
                    continue
                if included and not (lower_labels & included):
                    continue

                headers_list = (msg.get("payload") or {}).get("headers", [])
                header_map = {h["name"].lower(): h["value"] for h in headers_list if "name" in h}
                body = _extract_body(msg.get("payload") or {}).strip() or (msg.get("snippet") or "").strip()
                if not body:
                    continue

                source_dt = None
                if header_map.get("date"):
                    try:
                        parsed_dt = parsedate_to_datetime(header_map["date"])
                        source_dt = (
                            parsed_dt.replace(tzinfo=UTC)
                            if parsed_dt.tzinfo is None
                            else parsed_dt.astimezone(UTC)
                        )
                    except (TypeError, ValueError):
                        source_dt = None

                from_addrs = [a.lower() for _, a in getaddresses([header_map.get("from", "")]) if "@" in a]
                to_addrs = [a.lower() for _, a in getaddresses([header_map.get("to", "")]) if "@" in a]
                cc_addrs = [a.lower() for _, a in getaddresses([header_map.get("cc", "")]) if "@" in a]
                participants = list(dict.fromkeys([*from_addrs, *to_addrs, *cc_addrs]))

                items.append(
                    {
                        "source": "gmail",
                        "source_id": msg_id,
                        "author": header_map.get("from"),
                        "channel_or_subject": header_map.get("subject", "(No subject)"),
                        "url": f"https://mail.google.com/mail/u/0/#inbox/{msg_id}",
                        "access_scope": (
                            [f"email:{p}" for p in participants]
                            if participants
                            else (["workspace:public"] + [f"label:{lbl}" for lbl in labels])
                        ),
                        "raw_text": body,
                        "source_timestamp": source_dt,
                        "source_metadata": {
                            "thread_id": msg.get("threadId"),
                            "labels": labels,
                            "from_email": from_addrs[0] if from_addrs else None,
                            "to_emails": to_addrs,
                            "cc_emails": cc_addrs,
                            "participants": participants,
                        },
                    }
                )

        return ConnectorSyncResult(items=items, next_cursor=next_cursor or None)
