"""LLM and configurable deterministic providers for Query Intent Routing."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import httpx

from agents.ollama import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    OllamaConfigError,
    OllamaError,
    OllamaOutputError,
    ollama_chat_json,
)
from agents.query_router.prompts import (
    QUERY_ROUTER_SYSTEM_PROMPT,
    build_query_router_user_prompt,
)


class QueryRouterProviderError(RuntimeError):
    """Base error raised by query router providers."""


class QueryRouterCredentialsError(QueryRouterProviderError):
    """Raised when required LLM credentials (e.g. ANTHROPIC_API_KEY) are missing."""


class QueryRouterOutputError(QueryRouterProviderError):
    """Raised when provider output is malformed or fails schema validation."""


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise QueryRouterOutputError(f"Query router returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise QueryRouterOutputError("Query router JSON output must be an object")
    return parsed


def _get_anthropic_error(resp: httpx.Response) -> str:
    """Extract a useful diagnostic message from an Anthropic API error response."""
    try:
        error_data = resp.json()
        error = error_data.get("error", {})

        if isinstance(error, dict):
            error_type = error.get("type", "unknown")
            error_message = error.get("message", "No error message provided")
        else:
            error_type = "unknown"
            error_message = str(error)

        return (
            f"Anthropic API error ({resp.status_code}): "
            f"{error_type} - {error_message}"
        )
    except (ValueError, AttributeError):
        return (
            f"Anthropic API error ({resp.status_code}): "
            "Unable to parse error response."
        )


class BaseQueryRouterProvider(ABC):
    """Interface for query intent classification backends."""

    provider_name: str
    model_name: str

    @abstractmethod
    def route_raw(self, *, query: str) -> dict[str, Any]:
        """Classify `query` into a raw dict adhering to `RawProviderRoutePayload`."""


class AnthropicQueryRouterProvider(BaseQueryRouterProvider):
    """Anthropic Claude Messages API client for Query Intent Routing."""

    provider_name = "anthropic"
    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "claude-sonnet-4-20250514",
        max_retries: int = 3,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model_name = model_name
        self.max_retries = max(1, max_retries)
        self.timeout_seconds = timeout_seconds

    def route_raw(self, *, query: str) -> dict[str, Any]:
        if not self.api_key:
            raise QueryRouterCredentialsError(
                "Missing ANTHROPIC_API_KEY. Set ANTHROPIC_API_KEY in .env (see .env.example) "
                "or explicitly enable QUERY_ROUTER_ALLOW_RULE_FALLBACK=true / QUERY_ROUTER_PROVIDER=rule_based."
            )

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self.model_name,
            "max_tokens": 500,
            "temperature": 0,
            "system": QUERY_ROUTER_SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": build_query_router_user_prompt(query=query)}],
        }

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(self.API_URL, headers=headers, json=body)
                if resp.status_code in {429, 500, 502, 503, 529} and attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue
                if resp.status_code in {401, 403}:
                    raise QueryRouterCredentialsError(_get_anthropic_error(resp))
                if resp.status_code >= 400:
                    raise QueryRouterProviderError(_get_anthropic_error(resp))
                data = resp.json()
                blocks = data.get("content") or []
                text_parts = [
                    b.get("text", "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "text"
                ]
                raw_out = "\n".join(text_parts).strip()
                if not raw_out:
                    raise QueryRouterOutputError("Anthropic returned empty text output")
                return _parse_json_object(raw_out)
            except (httpx.RequestError, ValueError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue
                break

        raise QueryRouterProviderError(
            f"Anthropic query router failed after {self.max_retries} attempts: {last_exc}"
        ) from last_exc


class OllamaQueryRouterProvider(BaseQueryRouterProvider):
    """Local Ollama HTTP API client for Query Intent Routing."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        model_name: str = DEFAULT_OLLAMA_MODEL,
        max_retries: int = 3,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.model_name = model_name.strip() or DEFAULT_OLLAMA_MODEL
        self.max_retries = max(1, max_retries)
        self.timeout_seconds = timeout_seconds

    def route_raw(self, *, query: str) -> dict[str, Any]:
        try:
            payload = ollama_chat_json(
                base_url=self.base_url,
                model_name=self.model_name,
                system_prompt=QUERY_ROUTER_SYSTEM_PROMPT,
                user_prompt=build_query_router_user_prompt(query=query),
                max_retries=self.max_retries,
                timeout_seconds=self.timeout_seconds,
                context_label="Ollama query router",
            )
        except OllamaConfigError as exc:
            raise QueryRouterCredentialsError(str(exc)) from exc
        except OllamaOutputError as exc:
            raise QueryRouterOutputError(str(exc)) from exc
        except OllamaError as exc:
            raise QueryRouterProviderError(str(exc)) from exc

        for list_field in ("entities", "decision_ids", "time_references"):
            if payload.get(list_field) is None:
                payload[list_field] = []
        return payload


_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|Q[1-4]\s*(?:20\d{2})?|20\d{2}|last\s+(?:week|month|quarter|year)|"
    r"this\s+(?:week|month|quarter|year)|over\s+time|past\s+\d+\s+(?:days|weeks|months|years))\b",
    re.IGNORECASE,
)
_ENTITY_PHRASE_RE = re.compile(
    r"\b(?:ADR-\d+|[A-Z][a-zA-Z0-9]+(?:\s+[A-Z0-9][a-zA-Z0-9.+_-]*){0,2})\b"
)
_STOP_ENTITIES = frozenset(
    {
        "Why",
        "What",
        "Who",
        "When",
        "How",
        "Where",
        "Which",
        "Find",
        "Show",
        "List",
        "Search",
        "Tell",
        "Explain",
        "Does",
        "Did",
        "Has",
        "Have",
        "Is",
        "Are",
        "Was",
        "Were",
        "This",
        "That",
        "The",
    }
)
_DOMAIN_LOWER_ENTITIES = (
    "payment gateway",
    "checkout",
    "pricing model",
    "feature flags",
    "usage metering",
    "webhook",
    "webhooks",
)

_UNSUPPORTED_RE = re.compile(
    r"\b(?:write\s+(?:python|javascript|sql|code)|solve\s+homework|weather\s+in|"
    r"capital\s+of\s+france|delete\s+all\s+slack|edit\s+my\s+gmail|tell\s+me\s+a\s+joke|"
    r"stock\s+price|recipe\s+for)\b",
    re.IGNORECASE,
)
_HISTORY_RE = re.compile(
    r"\b(?:chang(?:e|ed)\s+over\s+time|evolv(?:e|ed)|history|timeline|revers(?:e|ed|al)|"
    r"supersed(?:e|ed|ing)|earlier\s+decisions?|previously\s+decided)\b",
    re.IGNORECASE,
)
_IMPACT_RE = re.compile(
    r"\b(?:what\s+breaks|impact|affect(?:s|ed)?|blast\s+radius|depend(?:s|encies|ent)|"
    r"downstream|break\s+if\s+we\s+change|risk\s+of\s+changing)\b",
    re.IGNORECASE,
)
_WHY_RE = re.compile(
    r"\b(?:why|reason(?:ing)?|rationale|trade-?offs?|why\s+did\s+we|instead\s+of|rejected)\b",
    re.IGNORECASE,
)
_WHO_RE = re.compile(r"\b(?:who|whose|owner(?:ship)?|approved\s+by|decided\s+by)\b", re.IGNORECASE)
_WHEN_RE = re.compile(r"\b(?:when|what\s+date|what\s+time|which\s+quarter)\b", re.IGNORECASE)
_GENERAL_RE = re.compile(
    r"\b(?:find|search|discussions?|threads?|emails?|docs?|documents?|meetings?|mentions?|about|show)\b",
    re.IGNORECASE,
)


def _extract_entities_from_query(query: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for m in _ENTITY_PHRASE_RE.findall(query):
        parts = [p for p in m.split() if p not in _STOP_ENTITIES]
        if not parts:
            continue
        phrase = " ".join(parts)
        if phrase.lower() not in seen:
            seen.add(phrase.lower())
            found.append(phrase)
    q_low = query.lower()
    for term in _DOMAIN_LOWER_ENTITIES:
        if term in q_low and term not in seen:
            seen.add(term)
            found.append(term)
    return found


def rule_based_classify_query(query: str) -> dict[str, Any]:
    """Deterministic pattern-based query classifier used for tests or explicit rule fallback."""
    text = " ".join(query.split())
    entities = _extract_entities_from_query(text)
    decision_ids = _UUID_RE.findall(text)
    time_refs = _TIME_RE.findall(text)

    if _UNSUPPORTED_RE.search(text):
        return {
            "intent": "unsupported",
            "confidence": 0.92,
            "entities": entities,
            "decision_ids": decision_ids,
            "time_references": time_refs,
            "explanation": "Query is outside organizational decision memory scope (e.g., general trivia, external action, or code generation).",
            "clarification_prompt": None,
        }

    # Check multi-intent conflicts cleanly before picking primary intent
    matched: list[tuple[str, float]] = []
    if _IMPACT_RE.search(text):
        matched.append(("impact", 0.90))
    if _HISTORY_RE.search(text):
        matched.append(("history", 0.89))
    if _WHY_RE.search(text):
        matched.append(("why", 0.91))
    if _WHO_RE.search(text):
        matched.append(("who", 0.90))
    if _WHEN_RE.search(text):
        matched.append(("when", 0.89))

    if len(matched) == 1:
        intent, conf = matched[0]
        return {
            "intent": intent,
            "confidence": conf,
            "entities": entities,
            "decision_ids": decision_ids,
            "time_references": time_refs,
            "explanation": f"Matched '{intent}' organizational query pattern.",
            "clarification_prompt": None,
        }

    if len(matched) >= 2:
        # e.g. "Who decided why we switched when?" or conflicting multi-signal ambiguous ask
        # Note "Who approved X and when?" -> prioritized as who/when pair unless contradictory
        names = {m[0] for m in matched}
        if names == {"who", "when"}:
            return {
                "intent": "who",
                "confidence": 0.84,
                "entities": entities,
                "decision_ids": decision_ids,
                "time_references": time_refs,
                "explanation": "Matched combined ownership/time attribution query (WHO_WHEN).",
                "clarification_prompt": None,
            }
        return {
            "intent": "ambiguous",
            "confidence": 0.45,
            "entities": entities,
            "decision_ids": decision_ids,
            "time_references": time_refs,
            "explanation": f"Multiple competing query intents detected: {sorted(names)}.",
            "clarification_prompt": "Could you clarify whether you want decision rationale (why), downstream impact, ownership timeline, or general discussion search?",
        }

    if _GENERAL_RE.search(text) and (entities or len(text.split()) >= 4):
        return {
            "intent": "general",
            "confidence": 0.83,
            "entities": entities,
            "decision_ids": decision_ids,
            "time_references": time_refs,
            "explanation": "Matched general organizational content/discussion search.",
            "clarification_prompt": None,
        }

    # Short / underspecified query without clear decision intent
    return {
        "intent": "ambiguous",
        "confidence": 0.40,
        "entities": entities,
        "decision_ids": decision_ids,
        "time_references": time_refs,
        "explanation": "Query is too vague or underspecified to route to a confident retrieval strategy.",
        "clarification_prompt": "Please specify which decision, vendor, feature, or question (why, impact, who, when, history) you want to investigate.",
    }


class RuleBasedQueryRouterProvider(BaseQueryRouterProvider):
    """Explicitly configured deterministic rule-based query router."""

    provider_name = "rule_based"
    model_name = "deterministic-rules-v1"

    def route_raw(self, *, query: str) -> dict[str, Any]:
        return rule_based_classify_query(query)


class DeterministicTestQueryRouterProvider(BaseQueryRouterProvider):
    """Deterministic test provider strictly for unit/offline tests."""

    provider_name = "test-deterministic"

    def __init__(
        self,
        *,
        model_name: str = "test-router-v1",
        responder: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self.model_name = model_name
        self._responder = responder

    def route_raw(self, *, query: str) -> dict[str, Any]:
        if self._responder is not None:
            return self._responder(query)
        return rule_based_classify_query(query)
