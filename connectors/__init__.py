"""Source connectors package for Slack, Gmail, Google Drive, and Meeting Transcripts."""

from connectors.base import (
    BaseSourceConnector,
    ConnectorCredentialsError,
    ConnectorError,
    ConnectorSyncError,
    ConnectorSyncResult,
    OAuthTokenBundle,
)
from connectors.drive_connector import DriveConnector
from connectors.gmail_connector import GmailConnector
from connectors.google_workspace import (
    ORG_DELEGATED_SCOPES,
    BaseGoogleWorkspaceClient,
    FakeGoogleWorkspaceClient,
    HttpxGoogleWorkspaceClient,
    parse_service_account_info,
)
from connectors.slack_connector import (
    BaseSlackClient,
    FakeSlackClient,
    HttpxSlackClient,
    SlackChannel,
    SlackConnector,
    verify_slack_signature,
)
from connectors.transcript_parser import (
    ALLOWED_TRANSCRIPT_EXTENSIONS,
    MAX_TRANSCRIPT_BYTES,
    TranscriptValidationError,
    parse_transcript_upload,
)

CONNECTOR_REGISTRY: dict[str, BaseSourceConnector] = {
    "slack": SlackConnector(),
    "gmail": GmailConnector(),
    "drive": DriveConnector(),
}

__all__ = [
    "ALLOWED_TRANSCRIPT_EXTENSIONS",
    "CONNECTOR_REGISTRY",
    "MAX_TRANSCRIPT_BYTES",
    "ORG_DELEGATED_SCOPES",
    "BaseGoogleWorkspaceClient",
    "BaseSlackClient",
    "BaseSourceConnector",
    "ConnectorCredentialsError",
    "ConnectorError",
    "ConnectorSyncError",
    "ConnectorSyncResult",
    "DriveConnector",
    "FakeGoogleWorkspaceClient",
    "FakeSlackClient",
    "GmailConnector",
    "HttpxGoogleWorkspaceClient",
    "HttpxSlackClient",
    "OAuthTokenBundle",
    "SlackChannel",
    "SlackConnector",
    "TranscriptValidationError",
    "parse_service_account_info",
    "parse_transcript_upload",
    "verify_slack_signature",
]
