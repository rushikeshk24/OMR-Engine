# OrgMind Live Connector Setup & Verification Runbook

This guide explains how to wire real **Slack** and **Google Workspace (Gmail, Drive, Meet)** read-only connectors to OrgMind after deploying or running locally.

> **Security invariants:** Connector secrets live strictly server-side in `.env`, are encrypted at rest with Fernet (`TOKEN_ENCRYPTION_KEY`) in PostgreSQL `connections`, and are **never** returned by API endpoints or exposed in `VITE_*` variables.

---

## 1. Slack App (Organization-Wide Bot + Events API)

1. In [Slack API Apps](https://api.slack.com/apps), create a Slack App for your workspace.
2. Under **OAuth & Permissions -> Bot Token Scopes**, add read-only scopes only:
   - `channels:read`, `channels:history`
   - `groups:read`, `groups:history` (required only if capturing private channels with ACL participant restriction)
   - `users:read`, `users:read.email` (required for `PersonIdentity` matching)
3. Install the app to your workspace and copy the **Bot User OAuth Token** (`xoxb-...`).
4. Under **Basic Information -> App Credentials**, copy the **Signing Secret**.
5. *(Optional real-time Events API)* Under **Event Subscriptions**:
   - Enable events and set Request URL to `https://<your-domain>/sources/slack/webhook`.
   - Subscribe to bot events: `message.channels`, `message.groups`.
6. Configure `.env` (see `.env.example`):
   ```env
   SLACK_BOT_TOKEN=xoxb-...
   SLACK_SIGNING_SECRET=...
   # Optional OAuth install flow:
   SLACK_CLIENT_ID=...
   SLACK_CLIENT_SECRET=...
   OAUTH_REDIRECT_BASE_URL=https://<your-domain>
   ```
7. In the OrgMind UI (Admin only):
   - Open **Sources -> Connect Slack**, select channels under **Manage Scope**, keep `Exclude private channels` toggled according to privacy policy, and trigger **Sync now**.

---

## 2. Google Workspace (Domain-Wide Delegation & Meet) + OAuth Fallback

### Option A: Domain-Wide Delegation (Recommended for Organizations)
1. In Google Cloud Console, enable **Gmail API**, **Google Drive API**, **Google Meet REST API**, and **Admin SDK Directory API**.
2. Create a **Service Account**, enable **Domain-Wide Delegation (DWD)**, and download its JSON key.
3. In **Google Workspace Admin Console -> Security -> API Controls -> Domain-wide Delegation**, authorize the Service Account's Client ID with exact read-only scopes:
   - `https://www.googleapis.com/auth/gmail.readonly`
   - `https://www.googleapis.com/auth/drive.readonly`
   - `https://www.googleapis.com/auth/meetings.space.readonly`
   - `https://www.googleapis.com/auth/admin.directory.group.readonly`
4. Configure `.env` (single-line JSON string or file path):
   ```env
   GOOGLE_SERVICE_ACCOUNT_JSON={"type":"service_account","client_email":"...","private_key":"-----BEGIN PRIVATE KEY-----\n..."}
   # OR: GOOGLE_SERVICE_ACCOUNT_FILE=/run/secrets/google-sa.json
   GOOGLE_DELEGATED_SUBJECT=admin@yourcompany.com
   ```
5. In the OrgMind UI (Admin only): **Sources -> Connect Google Workspace**, choose scoped users, groups, Gmail labels, and Drive folders, then click **Sync now**.

### Option B: Admin OAuth Fallback (Non-Workspace / Personal Demo Gmail)
1. Create an OAuth 2.0 Web Client in Google Cloud Console with authorized redirect URI `<OAUTH_REDIRECT_BASE_URL>/sources/gmail/callback`.
2. Add read-only scopes (`gmail.readonly`, `drive.readonly`, `userinfo.email`).
3. Set in `.env`:
   ```env
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   OAUTH_REDIRECT_BASE_URL=http://localhost:8000
   ```

---

## 3. Non-Destructive Connector Readiness Verification

Run the built-in connector verification CLI from `backend/`:

```powershell
# Offline invariant + credential presence check (safe without API secrets)
.\.venv\Scripts\python.exe scripts\verify_connectors.py

# Read-only live probe when Slack/Google credentials are present in .env
.\.venv\Scripts\python.exe scripts\verify_connectors.py --live

# CI/staging gate requiring live credentials to succeed (exits 1 if BLOCKED)
.\.venv\Scripts\python.exe scripts\verify_connectors.py --strict-live
```

Expected statuses:
- `[PASS] slack.hmac_signature_check` and `[PASS] connectors.ssrf_guard` always run offline.
- `[BLOCKED]` lists the exact missing `.env` keys when Slack or Google credentials are absent.
- `[PASS] slack.live_api_probe` / `[PASS] google.live_dwd_probe` confirm read-only API connectivity without writing test messages or modifying external sources.
