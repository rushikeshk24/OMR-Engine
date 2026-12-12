"""Synthetic organizational dataset generator for OrgMind (Phase 2).

Generates realistic Slack threads, Gmail chains, Google Drive/RFC documents, and
meeting transcripts containing decisions, rationales, rejected alternatives,
owners, and dates. Output conforms to the Collector `RawItemIngest` schema.
"""

from __future__ import annotations

import random
from typing import Any

_SYNTHETIC_TEMPLATES: list[dict[str, Any]] = [
    {
        "source": "slack",
        "source_id": "C04VENDOR/1773321480.001200",
        "author": "Marcus Vance",
        "channel_or_subject": "#vendor-eval",
        "url": "https://acmecorp.slack.com/archives/C04VENDOR/p1773321480001200",
        "access_scope": ["workspace:public", "channel:#vendor-eval"],
        "source_timestamp": "2026-03-12T14:18:00Z",
        "raw_text": (
            "[14:18] Marcus Vance: Wrapped up the metering benchmark. Vendor X (Stripe Billing) "
            "supports idempotent usage webhooks out of the box and hit 118ms p95 in Frankfurt, "
            "saving ~6 engineering weeks over wrapping Vendor Y.\n"
            "[14:20] Elena Rostova: Legal confirmed Vendor Y lacks Frankfurt EU data residency "
            "guarantees until Q4.\n"
            "[14:22] Marcus Vance: Agreed — we are adopting Vendor X (Stripe Billing) over "
            "Vendor Y for Q3 usage metering despite Vendor Y quoting 12% lower base fees."
        ),
        "source_metadata": {
            "channel": "#vendor-eval",
            "participants": ["Marcus Vance", "Elena Rostova", "Priya Nair"],
            "decision_topic": "vendor_selection",
        },
    },
    {
        "source": "gmail",
        "source_id": "gmail_msg_20260316_pricing",
        "author": "David Chen",
        "channel_or_subject": "Re: Stripe Billing Enterprise Agreement & Volume Discount",
        "url": "https://mail.google.com/mail/u/0/#inbox/gmail_msg_20260316_pricing",
        "access_scope": ["workspace:public", "label:finance-vendor"],
        "source_timestamp": "2026-03-16T11:40:00Z",
        "raw_text": (
            "From: David Chen <david@acmecorp.com>\n"
            "To: finance-leadership@acmecorp.com, elena@acmecorp.com\n"
            "Date: 2026-03-16\n\n"
            "Signed off on the 12-month Vendor X (Stripe Billing) enterprise agreement with an "
            "18% volume discount on metered events. Rejected Vendor Y and an in-house Kafka "
            "billing service due to EU residency compliance and 6 weeks of custom proxy maintenance."
        ),
        "source_metadata": {
            "labels": ["finance-vendor", "contracts"],
            "thread_id": "thr_stripe_20260316",
            "decision_topic": "vendor_selection",
        },
    },
    {
        "source": "drive",
        "source_id": "drive_rfc_042_metering",
        "author": "Priya Nair",
        "channel_or_subject": "RFC-042: Usage-Based Metering & Checkout Integration",
        "url": "https://drive.google.com/file/d/drive_rfc_042_metering/view",
        "access_scope": ["workspace:public", "drive:engineering-rfcs"],
        "source_timestamp": "2026-03-14T09:15:00Z",
        "raw_text": (
            "RFC-042 — Usage-Based Metering Architecture (Owner: Priya Nair, Date: 2026-03-14).\n"
            "Decision: Route checkout usage events through the Stripe Billing Metering Adapter.\n"
            "Impact: Changing the checkout feature or webhook v1 signature header affects "
            "Billing Platform, Customer Portal, and Invoice Export jobs.\n"
            "Rejected Alternatives: In-house Kafka aggregator (too slow to staff) and Vendor Y "
            "EU proxy (introduces single point of failure)."
        ),
        "source_metadata": {
            "doc_type": "RFC",
            "folder": "engineering-rfcs",
            "decision_topic": "checkout_architecture",
        },
    },
    {
        "source": "meetings",
        "source_id": "meet_arch_sync_20260322",
        "author": "Elena Rostova",
        "channel_or_subject": "Architecture Sync — Webhook v1 Deprecation",
        "url": "https://meet.acmecorp.com/recordings/arch-sync-20260322",
        "access_scope": ["workspace:public", "team:engineering"],
        "source_timestamp": "2026-03-22T16:00:00Z",
        "raw_text": (
            "00:04:12 Elena Rostova: We decided to deprecate the webhook v1 HMAC signature header "
            "on June 30, 2026 and standardize on Ed25519 v2 signatures.\n"
            "00:05:01 Marcus Vance: Trade-off is asking 14 enterprise checkout integrations to "
            "rotate SDKs, but v1 replay windows failed our SOC 2 audit check. Option to extend v1 "
            "through Q4 was rejected by Security."
        ),
        "source_metadata": {
            "meeting_type": "Architecture Sync",
            "format": "vtt",
            "decision_topic": "api_security",
        },
    },
    {
        "source": "slack",
        "source_id": "C04ARCH/1773831600.004100",
        "author": "Priya Nair",
        "channel_or_subject": "#arch-rfc",
        "url": "https://acmecorp.slack.com/archives/C04ARCH/p1773831600004100",
        "access_scope": ["workspace:public", "channel:#arch-rfc"],
        "source_timestamp": "2026-03-18T10:20:00Z",
        "raw_text": (
            "[10:20] Priya Nair: Decision for ADR-019: Retain PostgreSQL 16 for immutable audit_log "
            "storage and workspace RBAC instead of migrating audit tables to Neo4j.\n"
            "[10:23] Devon Brooks: Confirmed — Neo4j stays dedicated to decision dependency traversal "
            "and impact analysis; Postgres gives transactional ACID guarantees for audit compliance."
        ),
        "source_metadata": {
            "channel": "#arch-rfc",
            "participants": ["Priya Nair", "Devon Brooks"],
            "decision_topic": "storage_architecture",
        },
    },
    {
        "source": "gmail",
        "source_id": "gmail_msg_20260310_pricing_model",
        "author": "Marcus Vance",
        "channel_or_subject": "Decision: Hybrid Seat + Metered Pricing Model for Q2",
        "url": "https://mail.google.com/mail/u/0/#inbox/gmail_msg_20260310_pricing_model",
        "access_scope": ["workspace:public", "label:gtm-pricing"],
        "source_timestamp": "2026-03-10T17:05:00Z",
        "raw_text": (
            "From: Marcus Vance <marcus@acmecorp.com>\n"
            "Date: 2026-03-10\n\n"
            "Following the Pricing Council review, Finance and Product approved a hybrid pricing "
            "model ($29/seat + metered API events). Pure flat-tier pricing was rejected because "
            "high-volume API customers exceeded margin targets."
        ),
        "source_metadata": {
            "labels": ["gtm-pricing"],
            "decision_topic": "pricing_model",
        },
    },
    {
        "source": "drive",
        "source_id": "drive_adr_021_feature_flags",
        "author": "Devon Brooks",
        "channel_or_subject": "ADR-021: Reversing In-House Feature Flags in Favor of OpenFeature",
        "url": "https://drive.google.com/file/d/drive_adr_021_feature_flags/view",
        "access_scope": ["workspace:public", "drive:engineering-rfcs"],
        "source_timestamp": "2026-03-25T13:30:00Z",
        "raw_text": (
            "ADR-021 (Owner: Devon Brooks, Date: 2026-03-25): Supersedes ADR-008.\n"
            "Decision: Replace our custom Redis feature flag service with OpenFeature + LaunchDarkly "
            "SDKs. Reversed the 2025 decision to build in-house because targeting rules for checkout "
            "canary rollouts caused two P1 incidents."
        ),
        "source_metadata": {
            "doc_type": "ADR",
            "supersedes": "ADR-008",
            "decision_topic": "feature_flags_reversal",
        },
    },
    {
        "source": "meetings",
        "source_id": "meet_compliance_20260324",
        "author": "Elena Rostova",
        "channel_or_subject": "Legal & Security Sync — EU Data Residency SLA",
        "url": "https://meet.acmecorp.com/recordings/legal-sync-20260324",
        "access_scope": ["workspace:public", "team:security"],
        "source_timestamp": "2026-03-24T15:00:00Z",
        "raw_text": (
            "00:11:05 Elena Rostova: We are setting the EU data residency SLA threshold to 99.95% "
            "for Frankfurt clusters, replacing the earlier 99.9% draft target.\n"
            "00:12:40 David Chen: Multi-AZ failover adds $4.2k/month, which we accepted over "
            "single-AZ to close three regulated DACH enterprise accounts."
        ),
        "source_metadata": {
            "meeting_type": "Legal & Security Sync",
            "format": "txt",
            "decision_topic": "eu_residency_sla",
        },
    },
    {
        "source": "slack",
        "source_id": "C04CHECKOUT/1774520000.000900",
        "author": "Priya Nair",
        "channel_or_subject": "#checkout-platform",
        "url": "https://acmecorp.slack.com/archives/C04CHECKOUT/p1774520000000900",
        "access_scope": ["workspace:public", "channel:#checkout-platform"],
        "source_timestamp": "2026-03-26T09:10:00Z",
        "raw_text": (
            "[09:10] Priya Nair: Checkout retry queue will use exponential backoff with a dead-letter "
            "topic in Redis/Celery rather than synchronous inline retries.\n"
            "[09:14] Marcus Vance: Inline retries risked cascading timeouts on the payment gateway."
        ),
        "source_metadata": {
            "channel": "#checkout-platform",
            "participants": ["Priya Nair", "Marcus Vance"],
            "decision_topic": "checkout_reliability",
        },
    },
    {
        "source": "gmail",
        "source_id": "gmail_msg_20260327_retention",
        "author": "Elena Rostova",
        "channel_or_subject": "Re: Standardize on 30-Day Raw Log Retention",
        "url": "https://mail.google.com/mail/u/0/#inbox/gmail_msg_20260327_retention",
        "access_scope": ["workspace:public", "label:security-compliance"],
        "source_timestamp": "2026-03-27T08:45:00Z",
        "raw_text": (
            "From: Elena Rostova <elena@acmecorp.com>\n"
            "Date: 2026-03-27\n\n"
            "Security and Platform agreed to standardize on 30-day raw debug log retention while "
            "keeping immutable audit logs for 365 days. Keeping 180 days of raw debug logs was "
            "rejected due to PII exposure risk and storage cost."
        ),
        "source_metadata": {
            "labels": ["security-compliance"],
            "decision_topic": "log_retention",
        },
    },
    {
        "source": "drive",
        "source_id": "drive_rfc_055_graphrag",
        "author": "Priya Nair",
        "channel_or_subject": "RFC-055: GraphRAG Hybrid Retrieval for Decision Provenance",
        "url": "https://drive.google.com/file/d/drive_rfc_055_graphrag/view",
        "access_scope": ["workspace:public", "drive:engineering-rfcs"],
        "source_timestamp": "2026-03-28T11:00:00Z",
        "raw_text": (
            "RFC-055 (Owner: Priya Nair, Date: 2026-03-28): OrgMind combines Neo4j Cypher traversal "
            "with ChromaDB semantic vector recall (`org_chunks`). Pure vector-only RAG was rejected "
            "because it cannot trace multi-hop DEPENDS_ON or SUPERSEDES chains for impact analysis."
        ),
        "source_metadata": {
            "doc_type": "RFC",
            "decision_topic": "retrieval_architecture",
        },
    },
    {
        "source": "meetings",
        "source_id": "meet_gtm_ops_20260329",
        "author": "Marcus Vance",
        "channel_or_subject": "GTM Ops Weekly — Self-Serve Trial Extensions",
        "url": "https://meet.acmecorp.com/recordings/gtm-ops-20260329",
        "access_scope": ["workspace:public", "team:gtm-ops"],
        "source_timestamp": "2026-03-29T14:30:00Z",
        "raw_text": (
            "00:18:20 Marcus Vance: We decided to pause automated self-serve trial extensions "
            "beyond 14 days and require Solutions Engineering approval for 30-day pilots.\n"
            "00:19:05 Devon Brooks: Unlimited automated extensions lowered conversion urgency, "
            "though we may revisit once in-app onboarding checklist ships."
        ),
        "source_metadata": {
            "meeting_type": "GTM Ops Weekly",
            "format": "vtt",
            "decision_topic": "trial_policy",
        },
    },
]


_RESTRICTED_TEMPLATES: list[dict[str, Any]] = [
    {
        "source": "slack",
        "source_id": "C04EXEC/1774001000.000100",
        "author": "Elena Rostova",
        "channel_or_subject": "#exec-compensation",
        "url": "https://acmecorp.slack.com/archives/C04EXEC/p1774001000000100",
        "access_scope": ["channel_id:C04EXEC"],
        "acl_scope": {"visibility": "restricted", "person_ids": [], "group_ids": []},
        "source_timestamp": "2026-03-30T10:00:00Z",
        "raw_text": (
            "[10:00] Elena Rostova: Decision for Q3 Executive Bonus Pool: Cap executive "
            "discretionary multiplier at 1.25x instead of 1.5x to preserve engineering hiring budget."
        ),
        "source_metadata": {
            "channel_id": "C04EXEC",
            "channel": "#exec-compensation",
            "is_private": True,
            "channel_members": ["U_ELENA", "U_DAVID"],
            "member_emails": {
                "U_ELENA": "elena@acmecorp.com",
                "U_DAVID": "david@acmecorp.com",
            },
            "decision_topic": "compensation",
        },
    },
    {
        "source": "gmail",
        "source_id": "gmail_msg_20260331_ma_restricted",
        "author": "Elena Rostova <elena@acmecorp.com>",
        "channel_or_subject": "Confidential: Term Sheet Counter-Offer for Vendor Z Acquisition",
        "url": "https://mail.google.com/mail/u/0/#inbox/gmail_msg_20260331_ma_restricted",
        "access_scope": ["email:elena@acmecorp.com", "email:david@acmecorp.com"],
        "source_timestamp": "2026-03-31T15:20:00Z",
        "raw_text": (
            "From: Elena Rostova <elena@acmecorp.com>\n"
            "To: David Chen <david@acmecorp.com>\n"
            "Date: 2026-03-31\n\n"
            "Decision: We approved a capped $4.2M earn-out counter-offer for Vendor Z and rejected "
            "an all-cash $5.5M buyout due to Q4 runway preservation."
        ),
        "source_metadata": {
            "from_email": "elena@acmecorp.com",
            "to_emails": ["david@acmecorp.com"],
            "cc_emails": [],
            "participants": ["elena@acmecorp.com", "david@acmecorp.com"],
            "labels": ["Confidential"],
            "decision_topic": "corp_dev",
        },
    },
    {
        "source": "drive",
        "source_id": "drive_restricted_soc2_audit_2026",
        "author": "Elena Rostova",
        "channel_or_subject": "Restricted: SOC 2 Penetration Test Remediation Exceptions",
        "url": "https://drive.google.com/file/d/drive_restricted_soc2_audit_2026/view",
        "access_scope": ["email:elena@acmecorp.com", "group:sec-ops@acmecorp.com"],
        "source_timestamp": "2026-04-01T11:00:00Z",
        "raw_text": (
            "Decision: Grant a 30-day risk exception for legacy webhook v1 rotation while enforcing "
            "Ed25519 signature validation on all tier-1 payment endpoints. Immediate hard shutoff was rejected."
        ),
        "source_metadata": {
            "permissions": [
                {"type": "user", "emailAddress": "elena@acmecorp.com", "id": "g-elena"},
                {"type": "group", "emailAddress": "sec-ops@acmecorp.com", "id": "sec-ops@acmecorp.com"},
            ],
            "decision_topic": "security",
        },
    },
]


def generate_synthetic_items(
    count: int = 12,
    seed: int = 42,
    *,
    include_restricted: bool = False,
) -> list[dict[str, Any]]:
    """Generate `count` normalized synthetic source records ready for Collector ingestion."""
    if count < 1:
        raise ValueError("count must be >= 1")

    pool = list(_SYNTHETIC_TEMPLATES)
    if include_restricted:
        pool.extend(_RESTRICTED_TEMPLATES)

    rng = random.Random(seed)
    indices = list(range(len(pool)))
    rng.shuffle(indices)

    if include_restricted and count >= 2:
        restricted_start = len(_SYNTHETIC_TEMPLATES)
        if not any(idx >= restricted_start for idx in indices[:count]):
            indices[count - 1] = restricted_start

    items: list[dict[str, Any]] = []
    for i in range(count):
        base = pool[indices[i % len(pool)]]
        cycle = i // len(pool)

        item = {
            "source": base["source"],
            "source_id": base["source_id"] if cycle == 0 else f"{base['source_id']}_batch{cycle}",
            "author": base["author"],
            "channel_or_subject": base["channel_or_subject"],
            "url": base["url"],
            "access_scope": list(base["access_scope"]),
            "acl_scope": dict(
                base.get("acl_scope") or {"visibility": "org", "person_ids": [], "group_ids": []}
            ),
            "source_timestamp": base["source_timestamp"],
            "raw_text": (
                base["raw_text"]
                if cycle == 0
                else f"{base['raw_text']}\n[Follow-up batch {cycle}] Reconfirmed by {base['author']}."
            ),
            "source_metadata": {**base["source_metadata"], "synthetic": True, "seed": seed, "batch_cycle": cycle},
        }
        items.append(item)

    return items
