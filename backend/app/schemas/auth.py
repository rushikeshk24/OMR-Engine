from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)
    provider: str = "password"


class UserPublic(BaseModel):
    id: str
    name: str
    email: EmailStr
    role: str
    workspace_id: str
    workspace_name: str | None = None
    avatar_initials: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class RoleResponse(BaseModel):
    id: str
    name: str
    description: str
    permissions: list[str]


class WorkspaceResponse(BaseModel):
    id: str
    name: str
    domain: str | None = None
    primary_focus: str | None = None
    data_residency: str
    retention_days: int
    exclude_direct_messages: bool
    auto_redact_pii: bool
    mirror_source_permissions: bool
    created_at: datetime


class WorkspaceUpdateRequest(BaseModel):
    name: str | None = None
    domain: str | None = None
    primary_focus: str | None = None
    data_residency: str | None = None
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    exclude_direct_messages: bool | None = None
    auto_redact_pii: bool | None = None
    mirror_source_permissions: bool | None = None


class MemberCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(min_length=8)
    role_name: str = Field(default="Viewer")


class MemberRoleUpdateRequest(BaseModel):
    role_name: str


class DependencyStatus(BaseModel):
    ok: bool
    error: str | None = None


class HealthResponse(BaseModel):
    status: str
    app: str
    environment: str
    services: dict[str, DependencyStatus]
