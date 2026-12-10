"""Secret blocking for a chat-completions style gateway hook.

The bug this module exists to prevent:

    A client re-sends the *entire* conversation history on every turn. If a
    hook scans all messages and raises on any secret, then one pasted secret
    poisons the conversation forever — every later turn is blocked and the
    user has no way to remove the offending content. That is an availability
    incident, not a security control.

Rule: block only what the user can still fix (the newest user message).
Redact secrets found anywhere else (history) so nothing leaves for the
provider, but let the conversation continue.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .detectors import detect_secrets, redact_secrets


@dataclass
class Verdict:
    blocked: list[str]   # secret labels found in the newest user message -> HTTP 400
    redacted: list[str]  # secret labels found in history -> masked in place, request continues


def _texts(content: Any) -> list[tuple[Any, str]]:
    """Yield (container, text) pairs for string or multipart message content."""
    if isinstance(content, str):
        return [(None, content)]
    out = []
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                out.append((part, part["text"]))
    return out


def process_messages(messages: list[dict[str, Any]]) -> Verdict:
    """Pure function over the message array. Mutates history in place (redaction)."""
    if not isinstance(messages, list) or not messages:
        return Verdict([], [])

    # newest user message = the last message with role == "user"
    newest_idx = max((i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"), default=-1)

    blocked: list[str] = []
    redacted: list[str] = []
    for i, msg in enumerate(messages):
        if not isinstance(msg, dict):
            continue
        for container, text in _texts(msg.get("content")):
            found = detect_secrets(text)
            if not found:
                continue
            if i == newest_idx:
                blocked.extend(found)
            else:
                redacted.extend(found)
                clean = redact_secrets(text)
                if container is None:
                    msg["content"] = clean
                else:
                    container["text"] = clean
    return Verdict(sorted(set(blocked)), sorted(set(redacted)))


# --- the buggy original, kept only so the mutation test can prove the tests catch it ---

def process_messages_scan_everything(messages: list[dict[str, Any]]) -> Verdict:
    blocked: list[str] = []
    for msg in messages or []:
        if isinstance(msg, dict):
            for _, text in _texts(msg.get("content")):
                blocked.extend(detect_secrets(text))
    return Verdict(sorted(set(blocked)), [])
