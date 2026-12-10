"""Google Drive read-only connector (Google OAuth2 + Drive v3 Files/Changes API)."""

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


class DriveConnector(BaseSourceConnector):
    source_type = "drive"
    readonly_scopes = ("https://www.googleapis.com/auth/drive.readonly",)
    AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    API_BASE = "https://www.googleapis.com/drive/v3"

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
            raise ConnectorSyncError(f"Google Drive OAuth exchange failed ({resp.status_code})")
        data = resp.json()
        access_token = data.get("access_token")
        if not access_token:
            raise ConnectorSyncError("Google Drive OAuth response missing access_token")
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
            raise ConnectorCredentialsError("Missing Google Drive OAuth access token")

        headers = {"Authorization": f"Bearer {access_token}"}
        files_meta: list[dict] = []
        next_cursor = cursor

        with httpx.Client(base_url=self.API_BASE, headers=headers, timeout=20.0) as client:
            if cursor:
                changes_resp = client.get(
                    "/changes",
                    params={
                        "pageToken": cursor,
                        "fields": "newStartPageToken,nextPageToken,changes(fileId,removed,file(id,name,mimeType,modifiedTime,webViewLink,owners(displayName)))",
                    },
                )
                changes_resp.raise_for_status()
                cdata = changes_resp.json()
                next_cursor = cdata.get("newStartPageToken") or cdata.get("nextPageToken") or cursor
                for ch in cdata.get("changes", []):
                    if not ch.get("removed") and ch.get("file"):
                        files_meta.append(ch["file"])
            else:
                list_resp = client.get(
                    "/files",
                    params={
                        "q": "trashed = false",
                        "pageSize": 50,
                        "fields": "files(id,name,mimeType,modifiedTime,webViewLink,owners(displayName))",
                    },
                )
                list_resp.raise_for_status()
                files_meta = list_resp.json().get("files", [])
                start_resp = client.get("/changes/startPageToken")
                if start_resp.status_code == 200:
                    next_cursor = start_resp.json().get("startPageToken")

            excluded = {s.lower() for s in (excluded_scopes or [])}
            items: list[dict] = []
            for f in files_meta:
                fid = f.get("id")
                name = f.get("name", "Untitled")
                mime = f.get("mimeType", "")
                if not fid or name.lower() in excluded:
                    continue

                if mime == "application/vnd.google-apps.document":
                    content_resp = client.get(f"/files/{fid}/export", params={"mimeType": "text/plain"})
                elif mime.startswith("text/"):
                    content_resp = client.get(f"/files/{fid}", params={"alt": "media"})
                else:
                    continue

                if content_resp.status_code >= 400:
                    continue
                text = content_resp.text.strip()
                if not text:
                    continue

                owners = f.get("owners") or []
                author = owners[0].get("displayName") if owners else None
                source_dt = None
                if f.get("modifiedTime"):
                    try:
                        source_dt = datetime.fromisoformat(
                            f["modifiedTime"].replace("Z", "+00:00")
                        ).astimezone(UTC)
                    except ValueError:
                        source_dt = None

                items.append(
                    {
                        "source": "drive",
                        "source_id": fid,
                        "author": author,
                        "channel_or_subject": name,
                        "url": f.get("webViewLink"),
                        "access_scope": ["workspace:public", f"drive:{fid}"],
                        "raw_text": text,
                        "source_timestamp": source_dt,
                        "source_metadata": {
                            "mime_type": mime,
                            "file_name": name,
                        },
                    }
                )

        return ConnectorSyncResult(items=items, next_cursor=next_cursor)
