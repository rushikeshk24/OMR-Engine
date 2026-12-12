"""Google Workspace org-level delegated client + Meet transcripts + token revocation."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import jwt

from connectors.base import (
    ConnectorCredentialsError,
    ConnectorSyncError,
    ConnectorSyncResult,
    validate_external_url,
)
from connectors.drive_connector import DriveConnector
from connectors.gmail_connector import GmailConnector

ORG_DELEGATED_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/meetings.space.readonly",
    "https://www.googleapis.com/auth/admin.directory.group.readonly",
)


ALLOWED_GOOGLE_TOKEN_HOSTS: set[str] = {
    "oauth2.googleapis.com",
    "accounts.google.com",
    "www.googleapis.com",
}


def parse_service_account_info(raw: dict[str, Any] | str) -> dict[str, Any]:
    """Parse and validate a Google service account credentials JSON payload."""
    if isinstance(raw, str):
        try:
            info = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ConnectorCredentialsError("Invalid GOOGLE_SERVICE_ACCOUNT_JSON format") from exc
    else:
        info = dict(raw)

    required = ("client_email", "private_key")
    missing = [key for key in required if not str(info.get(key) or "").strip()]
    if missing:
        raise ConnectorCredentialsError(
            f"Google service account JSON missing required fields: {', '.join(missing)}"
        )
    raw_token_uri = str(info.get("token_uri") or "").strip()
    if raw_token_uri:
        validate_external_url(
            raw_token_uri,
            allowed_hosts=ALLOWED_GOOGLE_TOKEN_HOSTS,
            require_https=True,
        )
    return info


class BaseGoogleWorkspaceClient(ABC):
    """Abstract client supporting Google domain-wide delegation and deterministic fakes."""

    @abstractmethod
    def mint_delegated_access_token(
        self,
        service_account_info: dict[str, Any],
        *,
        subject_email: str,
        scopes: tuple[str, ...],
    ) -> str:
        """Issue an OAuth access token impersonating `subject_email` via service account JWT."""

    @abstractmethod
    def list_group_members(self, access_token: str, *, group_email: str) -> list[str]:
        """Resolve member email addresses for a Google Group."""

    @abstractmethod
    def fetch_gmail_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_labels: list[str] | None = None,
        excluded_labels: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        """Fetch scoped Gmail messages for an impersonated user."""

    @abstractmethod
    def fetch_drive_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_folders: list[str] | None = None,
        excluded_names: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        """Fetch scoped Google Drive docs for an impersonated user."""

    @abstractmethod
    def fetch_meet_transcripts_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_folders: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        """Fetch Google Meet transcripts (Meet API / Drive) as `source='meet'` items."""

    @abstractmethod
    def revoke_token(self, token: str) -> None:
        """Revoke an OAuth token with Google."""


class HttpxGoogleWorkspaceClient(BaseGoogleWorkspaceClient):
    """Live Google Workspace API implementation via httpx and RS256 JWT assertion."""

    DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
    REVOKE_URI = "https://oauth2.googleapis.com/revoke"
    DIRECTORY_API_BASE = "https://admin.googleapis.com/admin/directory/v1"
    MEET_API_BASE = "https://meet.googleapis.com/v2"

    def __init__(self) -> None:
        self._gmail = GmailConnector()
        self._drive = DriveConnector()

    def mint_delegated_access_token(
        self,
        service_account_info: dict[str, Any],
        *,
        subject_email: str,
        scopes: tuple[str, ...],
    ) -> str:
        info = parse_service_account_info(service_account_info)
        token_uri = validate_external_url(
            str(info.get("token_uri") or self.DEFAULT_TOKEN_URI),
            allowed_hosts=ALLOWED_GOOGLE_TOKEN_HOSTS,
            require_https=True,
        )
        now = int(time.time())
        assertion_claims = {
            "iss": info["client_email"],
            "sub": subject_email,
            "scope": " ".join(scopes),
            "aud": token_uri,
            "iat": now,
            "exp": now + 3600,
        }
        try:
            signed_jwt = jwt.encode(assertion_claims, info["private_key"], algorithm="RS256")
        except Exception as exc:
            raise ConnectorCredentialsError(
                f"Failed to sign Google domain-wide delegation JWT: {exc}"
            ) from exc

        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                token_uri,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": signed_jwt,
                },
            )
        if resp.status_code >= 400:
            raise ConnectorSyncError(
                f"Google service-account impersonation failed for {subject_email} ({resp.status_code})"
            )
        token = resp.json().get("access_token")
        if not token:
            raise ConnectorSyncError("Google token response did not include access_token")
        return str(token)

    def list_group_members(self, access_token: str, *, group_email: str) -> list[str]:
        with httpx.Client(
            base_url=self.DIRECTORY_API_BASE,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15.0,
        ) as client:
            resp = client.get(f"/groups/{group_email}/members")
        if resp.status_code >= 400:
            raise ConnectorSyncError(
                f"Failed to resolve Google Group '{group_email}' ({resp.status_code})"
            )
        return [
            str(m["email"]).lower()
            for m in resp.json().get("members", [])
            if m.get("email") and m.get("type") == "USER"
        ]

    def fetch_gmail_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_labels: list[str] | None = None,
        excluded_labels: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        result = self._gmail.fetch_items(
            access_token=access_token,
            included_scopes=included_labels,
            excluded_scopes=excluded_labels,
            cursor=cursor,
        )
        for item in result.items:
            meta = dict(item.get("source_metadata") or {})
            meta["delegated_user"] = user_email
            item["source_metadata"] = meta
        return result

    def fetch_drive_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_folders: list[str] | None = None,
        excluded_names: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        result = self._drive.fetch_items(
            access_token=access_token,
            included_scopes=included_folders,
            excluded_scopes=excluded_names,
            cursor=cursor,
        )
        for item in result.items:
            meta = dict(item.get("source_metadata") or {})
            meta["delegated_user"] = user_email
            item["source_metadata"] = meta
        return result

    def fetch_meet_transcripts_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_folders: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        headers = {"Authorization": f"Bearer {access_token}"}
        items: list[dict[str, Any]] = []

        with httpx.Client(base_url=self.MEET_API_BASE, headers=headers, timeout=20.0) as client:
            records_resp = client.get("/conferenceRecords", params={"pageSize": 25})
            if records_resp.status_code == 200:
                for rec in records_resp.json().get("conferenceRecords", []):
                    rec_name = rec.get("name")
                    if not rec_name:
                        continue
                    rec_id = rec_name.rsplit("/", 1)[-1]
                    part_resp = client.get(f"/{rec_name}/participants")
                    attendees: list[str] = []
                    if part_resp.status_code == 200:
                        for p in part_resp.json().get("participants", []):
                            signed_in = p.get("signedinUser") or {}
                            email = signed_in.get("user") or signed_in.get("displayName")
                            if email:
                                attendees.append(str(email))

                    trans_resp = client.get(f"/{rec_name}/transcripts")
                    if trans_resp.status_code != 200:
                        continue
                    for tr in trans_resp.json().get("transcripts", []):
                        tr_name = tr.get("name")
                        if not tr_name:
                            continue
                        entries_resp = client.get(f"/{tr_name}/entries")
                        if entries_resp.status_code != 200:
                            continue
                        lines = [
                            f"{e.get('participant', 'Speaker')}: {(e.get('text') or '').strip()}"
                            for e in entries_resp.json().get("transcriptEntries", [])
                            if (e.get("text") or "").strip()
                        ]
                        if not lines:
                            continue
                        start_time = rec.get("startTime")
                        source_dt = None
                        if start_time:
                            try:
                                source_dt = datetime.fromisoformat(
                                    start_time.replace("Z", "+00:00")
                                ).astimezone(UTC)
                            except ValueError:
                                source_dt = None

                        normalized_attendees = list(dict.fromkeys([user_email, *attendees]))
                        items.append(
                            {
                                "source": "meet",
                                "source_id": f"meet:{rec_id}",
                                "author": user_email,
                                "channel_or_subject": f"Google Meet {rec_id}",
                                "raw_text": "\n".join(lines),
                                "access_scope": [f"email:{a}" for a in normalized_attendees],
                                "source_timestamp": source_dt,
                                "source_metadata": {
                                    "meeting_id": rec_id,
                                    "organizer": user_email,
                                    "attendees": normalized_attendees,
                                    "source_via": "meet_api",
                                    "acl": {
                                        "visibility": "restricted",
                                        "person_ids": normalized_attendees,
                                        "group_ids": [],
                                    },
                                },
                            }
                        )

        return ConnectorSyncResult(items=items, next_cursor=cursor)

    def revoke_token(self, token: str) -> None:
        if not token:
            return
        try:
            with httpx.Client(timeout=10.0) as client:
                client.post(self.REVOKE_URI, params={"token": token})
        except httpx.HTTPError:
            return


@dataclass
class FakeGoogleWorkspaceClient(BaseGoogleWorkspaceClient):
    """Deterministic fake Google Workspace client for testing org_delegated & Meet without credentials."""

    gmail_by_user: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    drive_by_user: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    meet_by_user: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    group_members: dict[str, list[str]] = field(default_factory=dict)
    impersonated_calls: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    revoked_tokens: list[str] = field(default_factory=list)

    def mint_delegated_access_token(
        self,
        service_account_info: dict[str, Any],
        *,
        subject_email: str,
        scopes: tuple[str, ...],
    ) -> str:
        parse_service_account_info(service_account_info)
        self.impersonated_calls.append((subject_email.lower(), scopes))
        return f"delegated-token:{subject_email.lower()}"

    def list_group_members(self, access_token: str, *, group_email: str) -> list[str]:
        return [m.lower() for m in self.group_members.get(group_email.lower(), [])]

    def fetch_gmail_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_labels: list[str] | None = None,
        excluded_labels: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        allowed = {lbl.lower() for lbl in (included_labels or []) if lbl}
        blocked = {lbl.lower() for lbl in (excluded_labels or []) if lbl}
        items: list[dict[str, Any]] = []
        for msg in self.gmail_by_user.get(user_email.lower(), []):
            labels = [str(lbl) for lbl in msg.get("labels", [])]
            lower_labels = {lbl.lower() for lbl in labels}
            if blocked and (lower_labels & blocked):
                continue
            if allowed and not (lower_labels & allowed):
                continue
            item = dict(msg)
            item.setdefault("source", "gmail")
            item.pop("labels", None)
            meta = dict(item.get("source_metadata") or {})
            meta["labels"] = labels
            meta["delegated_user"] = user_email
            item["source_metadata"] = meta
            items.append(item)
        return ConnectorSyncResult(items=items, next_cursor=f"gmail:{user_email}:cur-1")

    def fetch_drive_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_folders: list[str] | None = None,
        excluded_names: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        allowed_folders = {f.lower() for f in (included_folders or []) if f}
        blocked_names = {n.lower() for n in (excluded_names or []) if n}
        items: list[dict[str, Any]] = []
        for doc in self.drive_by_user.get(user_email.lower(), []):
            folder_id = str(doc.get("folder_id") or "").lower()
            name = str(doc.get("channel_or_subject") or "").lower()
            if name in blocked_names:
                continue
            if allowed_folders and folder_id not in allowed_folders:
                continue
            item = dict(doc)
            item.setdefault("source", "drive")
            item.pop("folder_id", None)
            meta = dict(item.get("source_metadata") or {})
            if folder_id:
                meta["folder_id"] = folder_id
            meta["delegated_user"] = user_email
            item["source_metadata"] = meta
            items.append(item)
        return ConnectorSyncResult(items=items, next_cursor=f"drive:{user_email}:cur-1")

    def fetch_meet_transcripts_for_user(
        self,
        access_token: str,
        *,
        user_email: str,
        included_folders: list[str] | None = None,
        cursor: str | None = None,
    ) -> ConnectorSyncResult:
        allowed_folders = {f.lower() for f in (included_folders or []) if f}
        items: list[dict[str, Any]] = []
        for tr in self.meet_by_user.get(user_email.lower(), []):
            folder_id = str(tr.get("folder_id") or "").lower()
            if allowed_folders and folder_id and folder_id not in allowed_folders:
                continue
            attendees = list(dict.fromkeys([str(a) for a in tr.get("attendees", [user_email])]))
            item = dict(tr)
            item["source"] = "meet"
            item.pop("folder_id", None)
            item.pop("attendees", None)
            item.setdefault("access_scope", [f"email:{a}" for a in attendees])
            meta = dict(item.get("source_metadata") or {})
            meta["attendees"] = attendees
            meta.setdefault("organizer", user_email)
            meta.setdefault("source_via", "meet_api")
            meta["acl"] = {
                "visibility": "restricted",
                "person_ids": attendees,
                "group_ids": [],
            }
            item["source_metadata"] = meta
            items.append(item)
        return ConnectorSyncResult(items=items, next_cursor=f"meet:{user_email}:cur-1")

    def revoke_token(self, token: str) -> None:
        if token:
            self.revoked_tokens.append(token)
