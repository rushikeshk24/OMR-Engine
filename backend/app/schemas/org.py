import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.schemas.auth import UserPublic, WorkspaceResponse

_DOMAIN_PATTERN = re.compile(
    r"^(?=.{3,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)

OrgRole = Literal["ADMIN", "EMPLOYEE"]
MembershipStatus = Literal["active", "deactivated"]


def validate_org_domain(value: str) -> str:
    """Validate and normalize an organization domain (e.g. acmecorp.com)."""
    normalized = value.strip().lower()
    if not _DOMAIN_PATTERN.match(normalized):
        raise ValueError(
            "Invalid domain format. Expected a valid domain such as 'acme.com'."
        )
    return normalized


class SignupOrgRequest(BaseModel):
    org_name: str = Field(min_length=2, max_length=255)
    domain: str = Field(min_length=3, max_length=255)
    admin_name: str = Field(min_length=1, max_length=255)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=255)

    @field_validator("domain")
    @classmethod
    def _validate_domain(cls, v: str) -> str:
        return validate_org_domain(v)

    @field_validator("org_name", "admin_name")
    @classmethod
    def _strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned


class MemberSummaryResponse(BaseModel):
    id: str
    user_id: str
    workspace_id: str
    name: str
    email: EmailStr
    role: OrgRole
    legacy_role: str
    status: MembershipStatus
    token_version: int
    created_at: datetime
    updated_at: datetime


class SignupOrgResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    workspace: WorkspaceResponse
    user: UserPublic
    membership: MemberSummaryResponse


class InvitationSummaryResponse(BaseModel):
    id: str
    workspace_id: str
    email: EmailStr
    role: OrgRole
    status: Literal["pending", "accepted", "expired"]
    expires_at: datetime
    accepted_at: datetime | None = None
    created_at: datetime


class MembersListResponse(BaseModel):
    members: list[MemberSummaryResponse]
    invitations: list[InvitationSummaryResponse]


class InviteMemberEntry(BaseModel):
    email: EmailStr
    role: OrgRole = "EMPLOYEE"


class MembersInviteRequest(BaseModel):
    invites: list[InviteMemberEntry] = Field(default_factory=list)
    emails: list[EmailStr] = Field(default_factory=list)
    role: OrgRole = "EMPLOYEE"

    @model_validator(mode="after")
    def _normalize_entries(self) -> "MembersInviteRequest":
        if not self.invites and not self.emails:
            raise ValueError("Provide at least one email in 'invites' or 'emails'.")
        combined: list[InviteMemberEntry] = list(self.invites)
        seen = {str(entry.email).lower() for entry in combined}
        for email in self.emails:
            normalized = str(email).lower()
            if normalized not in seen:
                combined.append(InviteMemberEntry(email=email, role=self.role))
                seen.add(normalized)
        self.invites = combined
        return self


class MembersInviteResponse(BaseModel):
    invited_count: int
    skipped_emails: list[str]
    invitations: list[InvitationSummaryResponse]


class MemberPatchRequest(BaseModel):
    role: OrgRole | None = None
    status: MembershipStatus | None = None
    action: Literal["deactivate", "reactivate"] | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_update(self) -> "MemberPatchRequest":
        if self.action == "deactivate":
            self.status = "deactivated"
        elif self.action == "reactivate":
            self.status = "active"
        if self.role is None and self.status is None:
            raise ValueError("Provide 'role', 'status', or 'action'.")
        return self


class AcceptInviteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=255)
    sso_provider: str | None = Field(default=None, min_length=2, max_length=64)
    sso_subject: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @model_validator(mode="after")
    def _check_auth_method(self) -> "AcceptInviteRequest":
        has_password = bool(self.password)
        has_sso = bool(self.sso_provider and self.sso_subject)
        if not has_password and not has_sso:
            raise ValueError(
                "Provide a 'password' or both 'sso_provider' and 'sso_subject'."
            )
        if bool(self.sso_provider) != bool(self.sso_subject):
            raise ValueError("Both 'sso_provider' and 'sso_subject' are required for SSO linking.")
        return self


class AcceptInviteResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic
    membership: MemberSummaryResponse
    workspace_name: str
