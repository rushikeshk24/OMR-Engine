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
from connectors.slack_connector import SlackConnector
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
    "BaseSourceConnector",
    "ConnectorCredentialsError",
    "ConnectorError",
    "ConnectorSyncError",
    "ConnectorSyncResult",
    "DriveConnector",
    "GmailConnector",
    "OAuthTokenBundle",
    "SlackConnector",
    "TranscriptValidationError",
    "parse_transcript_upload",
]
