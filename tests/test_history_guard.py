"""Tests for the history-vs-new-input rule.

These tests encode the incident: a secret pasted once must not block the rest
of the conversation, and no secret may ever leave for the provider.
"""
import copy

import pytest

from guardrail_evals.history_guard import process_messages

SECRET = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dGhpc19pc19ub3RfYV9yZWFsX3NpZw"


def conv(*pairs):
    return [{"role": r, "content": c} for r, c in pairs]


def test_secret_in_newest_user_message_is_blocked():
    v = process_messages(conv(("user", f"here is my key {SECRET}")))
    assert v.blocked == ["api_key"]


def test_secret_in_history_does_not_block_follow_up():
    """The incident: attach a secret, then ask an innocent question."""
    msgs = conv(("user", f"build log: {SECRET}"), ("assistant", "blocked"), ("user", "안들어가있잖아."))
    v = process_messages(msgs)
    assert v.blocked == []
    assert v.redacted == ["api_key"]


def test_history_is_redacted_in_place_and_original_is_gone():
    msgs = conv(("user", f"token {SECRET} end"), ("assistant", "ok"), ("user", "next"))
    process_messages(msgs)
    flat = " ".join(m["content"] for m in msgs)
    assert SECRET not in flat
    assert "[REDACTED:api_key]" in msgs[0]["content"]


def test_middle_position_bypass_is_still_redacted():
    """Attacker puts the secret in an earlier turn and keeps the last turn clean."""
    msgs = conv(("user", "hi"), ("user", f"{JWT}"), ("user", "summarise the above"))
    v = process_messages(msgs)
    assert v.blocked == []
    assert "jwt" in v.redacted
    assert JWT not in " ".join(m["content"] for m in msgs)


def test_clean_conversation_is_untouched():
    msgs = conv(("user", "sum 2 and 3"), ("assistant", "5"), ("user", "and times 4?"))
    before = copy.deepcopy(msgs)
    v = process_messages(msgs)
    assert v.blocked == [] and v.redacted == []
    assert msgs == before


def test_multipart_content_is_handled():
    msgs = [
        {"role": "user", "content": [{"type": "text", "text": f"log {SECRET}"}]},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": [{"type": "text", "text": "why did it fail?"}]},
    ]
    v = process_messages(msgs)
    assert v.blocked == []
    assert msgs[0]["content"][0]["text"].startswith("log [REDACTED:api_key]")


def test_newest_user_message_is_last_user_not_last_message():
    msgs = conv(("user", f"{SECRET}"), ("assistant", "I cannot help with that"))
    v = process_messages(msgs)
    assert v.blocked == ["api_key"]  # the user can still edit this one


@pytest.mark.parametrize("bad", [None, [], {}, [None], [{"role": "user"}], [{"role": "user", "content": 42}]])
def test_tolerates_malformed_input(bad):
    v = process_messages(bad)  # type: ignore[arg-type]
    assert v.blocked == [] and v.redacted == []
