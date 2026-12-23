"""Non-destructive readiness verification CLI for OrgMind Slack & Google Workspace connectors."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
for p in (str(BACKEND_ROOT), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from connectors.base import ConnectorSecurityError, validate_external_url  # noqa: E402
from connectors.google_workspace import (  # noqa: E402
    ORG_DELEGATED_SCOPES,
    HttpxGoogleWorkspaceClient,
    parse_service_account_info,
)
from connectors.slack_connector import (  # noqa: E402
    HttpxSlackClient,
    SlackConnector,
    verify_slack_signature,
)

from app.core.config import get_settings  # noqa: E402


@dataclass
class CheckResult:
    name: str
    status: str  # "PASS" | "BLOCKED" | "FAIL"
    detail: str


def run_connector_readiness_checks(*, execute_live: bool = False) -> list[CheckResult]:
    """Run local safety invariants and optional live read-only Slack/Google verification."""
    settings = get_settings()
    results: list[CheckResult] = []

    # 1. Local HMAC-SHA256 webhook signature invariant
    secret = "verify-hmac-secret"
    ts = str(int(time.time()))
    body = b'{"type":"event_callback","event":{"type":"message"}}'
    digest = hmac.new(secret.encode(), b"v0:" + ts.encode() + b":" + body, hashlib.sha256).hexdigest()
    hmac_ok = verify_slack_signature(
        signing_secret=secret,
        timestamp=ts,
        signature=f"v0={digest}",
        raw_body=body,
        now_ts=int(ts),
    )
    bad_hmac = not verify_slack_signature(
        signing_secret=secret,
        timestamp=ts,
        signature="v0=tampered",
        raw_body=body,
        now_ts=int(ts),
    )
    results.append(
        CheckResult(
            name="slack.hmac_signature_check",
            status="PASS" if (hmac_ok and bad_hmac) else "FAIL",
            detail="Verified Slack v0 HMAC-SHA256 validation & tamper rejection.",
        )
    )

    # 2. SSRF external URL validation invariant
    ssrf_blocked = False
    try:
        validate_external_url("http://169.254.169.254/latest/meta-data", require_https=False)
    except ConnectorSecurityError:
        ssrf_blocked = True
    results.append(
        CheckResult(
            name="connectors.ssrf_guard",
            status="PASS" if ssrf_blocked else "FAIL",
            detail="Verified cloud-metadata SSRF blocking.",
        )
    )

    # 3. Slack OAuth / Bot Token & Signing Secret config
    missing_slack: list[str] = []
    if not settings.slack_bot_token.strip():
        missing_slack.append("SLACK_BOT_TOKEN")
    if not settings.slack_signing_secret.strip():
        missing_slack.append("SLACK_SIGNING_SECRET")

    if missing_slack:
        results.append(
            CheckResult(
                name="slack.live_credentials",
                status="BLOCKED",
                detail=f"BLOCKED: Missing {', '.join(missing_slack)} in environment / .env.",
            )
        )
    elif not execute_live:
        results.append(
            CheckResult(
                name="slack.live_credentials",
                status="PASS",
                detail="Slack bot token and signing secret are present (pass --live to probe Slack API).",
            )
        )
    else:
        try:
            with httpx.Client(
                base_url="https://slack.com/api",
                headers={"Authorization": f"Bearer {settings.slack_bot_token.strip()}"},
                timeout=15.0,
            ) as cli:
                auth_resp = cli.post("/auth.test")
                auth_data = auth_resp.json()
            if not auth_data.get("ok"):
                results.append(
                    CheckResult(
                        name="slack.live_api_probe",
                        status="FAIL",
                        detail=f"Slack auth.test returned error: {auth_data.get('error')}",
                    )
                )
            else:
                channels = HttpxSlackClient().list_channels(
                    settings.slack_bot_token.strip(), exclude_private=False
                )
                results.append(
                    CheckResult(
                        name="slack.live_api_probe",
                        status="PASS",
                        detail=(
                            f"Slack connected to team '{auth_data.get('team')}' "
                            f"({len(channels)} visible channels; scopes={','.join(SlackConnector.readonly_scopes)})."
                        ),
                    )
                )
        except Exception as exc:
            results.append(
                CheckResult(
                    name="slack.live_api_probe",
                    status="FAIL",
                    detail=f"Slack probe failed: {type(exc).__name__}: {exc}",
                )
            )

    # 4. Google Workspace DWD / OAuth config
    sa_raw = settings.google_service_account_json.strip()
    if not sa_raw and settings.google_service_account_file.strip():
        sa_path = Path(settings.google_service_account_file.strip())
        if sa_path.exists():
            sa_raw = sa_path.read_text(encoding="utf-8").strip()
    impersonate = settings.google_delegated_subject.strip()
    has_oauth = bool(settings.google_client_id.strip() and settings.google_client_secret.strip())

    if not sa_raw and not has_oauth:
        results.append(
            CheckResult(
                name="google.live_credentials",
                status="BLOCKED",
                detail=(
                    "BLOCKED: Missing GOOGLE_SERVICE_ACCOUNT_JSON (or GOOGLE_SERVICE_ACCOUNT_FILE) "
                    "+ GOOGLE_DELEGATED_SUBJECT (or GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET for OAuth fallback)."
                ),
            )
        )
    elif sa_raw:
        try:
            sa_info = parse_service_account_info(sa_raw)
            if not impersonate:
                results.append(
                    CheckResult(
                        name="google.dwd_credentials",
                        status="BLOCKED",
                        detail="BLOCKED: Google service account valid, but GOOGLE_DELEGATED_SUBJECT is empty.",
                    )
                )
            elif not execute_live:
                results.append(
                    CheckResult(
                        name="google.dwd_credentials",
                        status="PASS",
                        detail=(
                            f"Service account JSON parsed for client '{sa_info['client_email']}' "
                            f"(impersonating '{impersonate}'; pass --live to mint token)."
                        ),
                    )
                )
            else:
                g_client = HttpxGoogleWorkspaceClient()
                token = g_client.mint_delegated_access_token(
                    sa_info, subject_email=impersonate, scopes=ORG_DELEGATED_SCOPES
                )
                sync_res = g_client.fetch_gmail_for_user(
                    token, user_email=impersonate, cursor=None
                )
                del token
                results.append(
                    CheckResult(
                        name="google.live_dwd_probe",
                        status="PASS",
                        detail=f"DWD impersonation succeeded for {impersonate}; Gmail sample items={len(sync_res.items)}.",
                    )
                )
        except Exception as exc:
            results.append(
                CheckResult(
                    name="google.live_dwd_probe",
                    status="FAIL",
                    detail=f"Google DWD check failed: {type(exc).__name__}: {exc}",
                )
            )
    else:
        results.append(
            CheckResult(
                name="google.oauth_credentials",
                status="PASS",
                detail=(
                    f"Google OAuth fallback client credentials configured "
                    f"(redirect_base={settings.oauth_redirect_base_url or 'unset'})."
                ),
            )
        )

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify OrgMind Slack & Google connector readiness.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Execute read-only live Slack / Google API checks when credentials exist.",
    )
    parser.add_argument(
        "--strict-live",
        action="store_true",
        help="Exit non-zero if any live check is BLOCKED due to missing credentials.",
    )
    args = parser.parse_args()
    results = run_connector_readiness_checks(execute_live=args.live or args.strict_live)
    has_fail = False
    has_blocked = False
    for r in results:
        print(f"[{r.status}] {r.name}: {r.detail}")
        if r.status == "FAIL":
            has_fail = True
        elif r.status == "BLOCKED":
            has_blocked = True
    if has_fail or (args.strict_live and has_blocked):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
