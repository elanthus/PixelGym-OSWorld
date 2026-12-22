"""Single-attempt transports for the randomized form. No SDK retries or provider fallback."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from pixelgym.grounding.v5 import claude_code_policy as claude
from pixelgym.serialization import canonical_json_bytes

GPT = "openai/gpt-5.4-mini"
HAIKU = "claude-haiku-4-5-20251001"
CLI_VERSION = "2.1.311 (Claude Code)"
MODELS = (GPT, HAIKU)
CAP = Decimal(10)
RESERVE = Decimal("0.01")
BACKOFF = (2, 8)
# Ordinary transport failures with an unknown outcome. Every other category needs the owner.
LOSABLE = re.compile(
    r"timeout_after_send|connection_lost_after_send|openrouter_(?:http|error)_(?:408|429|5\d\d)"
)
ROUTING = {
    "only": ["openai"],
    "allow_fallbacks": False,
    "require_parameters": True,
    "max_price": {"prompt": 0.75, "completion": 4.5},
}
COMMAND = (
    "claude",
    "--print",
    "--verbose",
    "--restricted",
    "--model",
    HAIKU,
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--tools",
    "",
    "--strict-mcp-config",
    "--no-chrome",
    "--no-session-persistence",
    "--permission-mode",
    "dontAsk",
    "--max-turns",
    "1",
    "--system-prompt",
    "Answer the screenshot question with only the requested JSON object.",
)

# When a response reaches the output limit, the pinned CLI adds this message and asks again, up
# to three times, despite --max-turns 1. Checked against two live streams on 2026-12-15.
CONTINUE = "Output token limit hit"
# What the strict single-turn parser reports for such a stream. cut_off checks the rest itself.
CUT_OFF_VIOLATIONS = frozenset(
    {
        "assistant_event_count_mismatch",
        "assistant_result_text_mismatch",
        "assistant_text_count_mismatch",
        "claude_result_error",
        "claude_turn_count_exceeded",
        "invalid_assistant_content",
        "invalid_extended_stream_identity",
        "invalid_thinking_telemetry",
        "resolved_model_count_mismatch",
        "unauthorized_event:user",
    }
)


@dataclass(frozen=True)
class Reply:
    text: str
    usage: dict[str, Any]
    cost: Decimal
    resolved_model: str
    informational_usd: Decimal | None = None
    truncated: bool = False


class BeforeSend(Exception):
    """No inference request could have reached the server."""


class QuotaRejected(Exception):
    """Claude rejected this request before generating a response."""


class Unverified(ValueError):
    """A response that cannot be accepted. The category is fixed text or an integer code."""

    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


def failure_category(exc: Exception) -> str:
    """Label a failed attempt for the journal. Exception text may quote a provider: omit it."""
    if isinstance(exc, Unverified):
        return exc.category
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "timeout_after_send"
    if isinstance(exc, (ConnectionError, http.client.HTTPException)):
        return "connection_lost_after_send"
    if isinstance(exc, json.JSONDecodeError):
        return "malformed_json"
    if isinstance(exc, KeyError):
        return "missing_field"
    return "unclassified_" + type(exc).__name__


def losable(category: str) -> bool:
    return LOSABLE.fullmatch(category) is not None


def payload(model: str, prompt: str, png: bytes) -> dict[str, Any]:
    """The entire model-facing boundary. No paths, example IDs, candidates or labels."""
    encoded = base64.b64encode(png).decode("ascii")
    text = {"type": "text", "text": prompt}
    if model == HAIKU:
        image = {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": encoded},
        }
        return {"type": "user", "message": {"role": "user", "content": [image, text]}}
    if model != GPT:
        raise ValueError("unplanned model")
    url = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}}
    return {
        "model": GPT,
        "messages": [{"role": "user", "content": [url, text]}],
        "provider": ROUTING,
        "reasoning": {"effort": "low"},
        "max_tokens": 512,
    }


def check_key(data: dict[str, Any]) -> None:
    """Require a provider-side, non-renewing hard limit in addition to the local ledger."""
    if data["limit"] is None or data["limit_remaining"] is None:
        raise ValueError("OpenRouter key has no spending limit")
    limit = Decimal(str(data["limit"]))
    remaining = Decimal(str(data["limit_remaining"]))
    if not (0 < limit <= CAP and RESERVE <= remaining <= limit and data["limit_reset"] is None):
        raise ValueError("require a dedicated non-resetting OpenRouter key capped at $10 or less")


def _router(key: str, body: bytes | None) -> dict[str, Any]:
    conn = http.client.HTTPSConnection("openrouter.ai", timeout=120)
    try:
        try:
            conn.connect()
        except (socket.gaierror, ConnectionError, TimeoutError) as exc:
            raise BeforeSend from exc
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if body is None:
            conn.request("GET", "/api/v1/key", headers=headers)
        else:
            conn.request("POST", "/api/v1/chat/completions", body, headers)
        response = conn.getresponse()
        if response.status != 200:
            raise Unverified(f"openrouter_http_{response.status}")
        result: dict[str, Any] = json.load(response)
        return result
    finally:
        conn.close()


def router_reply(body: dict[str, Any]) -> Reply:
    # OpenRouter can report an upstream failure inside an HTTP 200 body or a choice.
    for part in (body, *(body.get("choices") or [])):
        if error := part.get("error"):
            code = error.get("code") if isinstance(error, dict) else None
            raise Unverified(f"openrouter_error_{code if type(code) is int else 'other'}")
    if body["provider"] != "OpenAI" or body["model"] not in (GPT, GPT + "-20260317"):
        raise Unverified("openrouter_unexpected_route")
    usage = body["usage"]
    cost = Decimal(str(usage["cost"]))
    if not cost.is_finite() or cost < 0 or cost > RESERVE:
        raise Unverified("openrouter_unverified_charge")
    (choice,) = body["choices"]
    if choice.get("finish_reason") not in ("stop", "length", "content_filter"):
        raise Unverified("openrouter_unconfirmed_completion")
    text = choice["message"].get("content")
    return Reply(
        text if isinstance(text, str) else "",
        usage,
        cost,
        body["model"],
        truncated=choice["finish_reason"] == "length",
    )


def cut_off(
    events: list[dict[str, Any]], result: dict[str, Any], code: int, parsed: Any
) -> Reply | None:
    """Keep only the first response when the CLI continued past the output limit.

    OpenRouter returns a cut-off GPT response once, so later Claude turns would be extra
    chances. They are discarded, but every turn must still pass the identity checks.
    """
    asks = [i for i, e in enumerate(events) if e["type"] == "user"]
    if not asks:
        return None
    assistants = [e for e in events if e["type"] == "assistant"]
    gave_up = [
        e
        for e in assistants
        if e["message"]["model"] == "<synthetic>" and e.get("error") == "max_output_tokens"
    ]
    answers = [e for e in assistants if e not in gave_up]
    first = [e for e in events[: asks[0]] if e in answers]
    blocks = [b for e in answers for b in e["message"]["content"]]
    messages = [events[i]["message"]["content"] for i in asks]
    session = events[0].get("session_id")
    if not (
        set(parsed.policy_violations) <= CUT_OFF_VIOLATIONS
        and first
        and all(events[i].get("isSynthetic") is True for i in asks)
        and all(len(m) == 1 and m[0]["type"] == "text" for m in messages)
        and all(m[0]["text"].startswith(CONTINUE) for m in messages)
        and all(e["message"]["model"] == HAIKU for e in answers)
        and all(b["type"] == "thinking" or isinstance(b.get("text"), str) for b in blocks)
        and set(result.get("modelUsage") or {}) == {HAIKU}
        and isinstance(session, str)
        and session.strip()
        and all(e.get("session_id") == session for e in events)
        and result.get("num_turns") == len(asks) + 1
        and code == len(gave_up)
        and result.get("is_error") is bool(gave_up)
        and parsed.usage is not None
    ):
        raise Unverified("claude_unverified_stream")
    text = "".join(b["text"] for e in first for b in e["message"]["content"] if b["type"] == "text")
    return Reply(
        text, parsed.usage, Decimal(0), HAIKU, parsed.informational_cost_usd, truncated=True
    )


def cli_reply(stdout: str, code: int) -> Reply:
    events = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    (result,) = [e for e in events if e["type"] == "result"]
    limits = [e["rate_limit_info"] for e in events if e["type"] == "rate_limit_event"]
    if any(item.get("isUsingOverage") for item in limits):
        raise Unverified("claude_overage_active")
    assistants = [e for e in events if e["type"] == "assistant"]
    # Never classify a normal answer by looking for error-like prose in its text.
    if code in (0, 1) and result.get("is_error") is True and result.get("modelUsage") == {}:
        usage = result.get("usage") or {}
        if (
            result.get("total_cost_usd") == 0
            and usage.get("input_tokens") == usage.get("output_tokens") == 0
            and not usage.get("cache_read_input_tokens")
            and not usage.get("cache_creation_input_tokens")
            and len(assistants) <= 1
            and all(e["message"]["model"] == "<synthetic>" for e in assistants)
        ):
            if any(item.get("status") == "rejected" for item in limits) or any(
                e.get("error") in ("rate_limit", "rate_limit_error") for e in assistants
            ):
                raise QuotaRejected
            if (
                assistants
                and assistants[0].get("error") == "server_error"
                and str(result.get("result")).endswith(
                    ("(EAI_AGAIN)", "(ECONNREFUSED)", "(ENETUNREACH)", "(ENOTFOUND)")
                )
            ):
                raise BeforeSend
    parsed = claude._parse_stream(stdout)
    if reply := cut_off(events, result, code, parsed):
        return reply
    if (
        code
        or parsed.policy_violations
        or parsed.resolved_model != HAIKU
        or parsed.usage is None
        or result.get("num_turns") != 1
    ):
        raise Unverified("claude_unverified_stream")
    return Reply(parsed.content, parsed.usage, Decimal(0), HAIKU, parsed.informational_cost_usd)


class LiveRoutes:
    """Construct only after phase approval. Do not inherit alternative provider credentials."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.key = os.environ["OPENROUTER_API_KEY"]
        self.env = {
            k: os.environ[k] for k in ("HOME", "PATH", "USER", "LANG", "TMPDIR") if k in os.environ
        }
        self.env["CLAUDE_CODE_MAX_RETRIES"] = "0"
        self.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "512"
        self.env["DISABLE_AUTOUPDATER"] = "1"
        version = self._command(("claude", "--version"), b"")
        auth = self._command(("claude", "auth", "status", "--json"), b"")
        identity = json.loads(auth.stdout)
        if (
            version.returncode
            or version.stdout.decode().strip() != CLI_VERSION
            or auth.returncode
            or identity.get("loggedIn") is not True
            or identity.get("authMethod") != "claude.ai"
            or identity.get("subscriptionType") != "max"
            or identity.get("apiProvider") != "firstParty"
        ):
            raise ValueError("expected pinned Claude Code with Max subscription")
        # This read-only check may be repeated even after an ambiguous connection loss.
        for attempt in range(len(BACKOFF) + 1):
            try:
                check_key(_router(self.key, None)["data"])
                break
            except (BeforeSend, TimeoutError, ConnectionError, http.client.IncompleteRead):
                if attempt == len(BACKOFF):
                    raise RuntimeError("OpenRouter budget check unavailable") from None
                time.sleep(BACKOFF[attempt])

    def _command(self, args: tuple[str, ...], body: bytes) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            args,
            input=body,
            cwd=self.directory,
            env=self.env,
            capture_output=True,
            timeout=180,
            check=False,
        )

    def __call__(self, model: str, prompt: str, png: bytes) -> Reply:
        body = canonical_json_bytes(payload(model, prompt, png))
        if model == GPT:
            return router_reply(_router(self.key, body))
        process = self._command(COMMAND, body + b"\n")
        return cli_reply(process.stdout.decode(), process.returncode)
