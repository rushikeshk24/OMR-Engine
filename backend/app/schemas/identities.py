from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class PersonIdentityResponse(BaseModel):
    id: str
    workspace_id: str
    person_id: str
    provider: str
    external_id: str
    email: str | None = None
    display_name: str | None = None
    status: Literal["matched", "external"]
    created_at: datetime


class IdentitiesListResponse(BaseModel):
    total: int
    matched: list[PersonIdentityResponse]
    unmatched: list[PersonIdentityResponse]
    items: list[PersonIdentityResponse]


class IdentityLinkRequest(BaseModel):
    identity_id: str = Field(min_length=1, max_length=64)
    target_user_id: str | None = Field(default=None, max_length=64)
    target_person_id: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _ensure_target(self) -> "IdentityLinkRequest":
        if not (self.target_user_id or self.target_person_id or self.email):
            raise ValueError(
                "Provide 'target_user_id', 'target_person_id', or 'email' to link an identity."
            )
        return self
