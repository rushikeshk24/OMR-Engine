import smtplib
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class InviteEmailPayload:
    to_email: str
    workspace_name: str
    inviter_name: str
    invite_url: str
    role: str
    expires_at: datetime


class BaseEmailSender(ABC):
    """Abstract email delivery interface for organization invitations."""

    @abstractmethod
    def send_invite_email(self, payload: InviteEmailPayload) -> None:
        """Deliver an organization invitation email."""


class ConsoleEmailSender(BaseEmailSender):
    """Development/console sender that records dispatches without logging raw secrets/PII."""

    def __init__(self, *, on_send: Callable[[InviteEmailPayload], None] | None = None) -> None:
        self.on_send = on_send
        self.sent_messages: list[InviteEmailPayload] = []

    def send_invite_email(self, payload: InviteEmailPayload) -> None:
        self.sent_messages.append(payload)
        if self.on_send is not None:
            self.on_send(payload)
        base_url = payload.invite_url.rsplit("/", 1)[0]
        domain = payload.to_email.split("@")[-1] if "@" in payload.to_email else "unknown"
        logger.info(
            "dev_invite_email_dispatched",
            workspace_name=payload.workspace_name,
            recipient_domain=domain,
            role=payload.role,
            invite_link_template=f"{base_url}/[redacted]",
            expires_at=payload.expires_at.isoformat(),
        )


class SmtpEmailSender(BaseEmailSender):
    """SMTP email delivery configured from environment variables."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 587,
        username: str = "",
        password: str = "",
        from_email: str = "noreply@orgmind.local",
        use_tls: bool = True,
    ) -> None:
        self.host = host.strip()
        self.port = port
        self.username = username.strip()
        self.password = password
        self.from_email = from_email.strip()
        self.use_tls = use_tls

    def send_invite_email(self, payload: InviteEmailPayload) -> None:
        if not self.host:
            raise RuntimeError("SMTP_HOST must be configured when EMAIL_PROVIDER=smtp")

        msg = EmailMessage()
        msg["Subject"] = f"You are invited to join {payload.workspace_name} on OrgMind"
        msg["From"] = self.from_email
        msg["To"] = payload.to_email
        msg.set_content(
            f"{payload.inviter_name} invited you to join {payload.workspace_name} on OrgMind "
            f"as {payload.role}.\n\n"
            f"Accept your single-use invitation link (expires {payload.expires_at.isoformat()}):\n"
            f"{payload.invite_url}\n"
        )

        with smtplib.SMTP(self.host, self.port, timeout=15.0) as smtp:
            if self.use_tls:
                smtp.starttls()
            if self.username and self.password:
                smtp.login(self.username, self.password)
            smtp.send_message(msg)


def build_email_sender() -> BaseEmailSender:
    """Build configured EmailSender (`console` or `smtp`)."""
    settings = get_settings()
    provider = settings.email_provider.strip().lower()
    if provider == "smtp":
        return SmtpEmailSender(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_user,
            password=settings.smtp_password,
            from_email=settings.smtp_from_email,
            use_tls=settings.smtp_use_tls,
        )
    if provider == "console":
        return ConsoleEmailSender()
    raise ValueError(f"Unsupported email_provider '{settings.email_provider}'")
