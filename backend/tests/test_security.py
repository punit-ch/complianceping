import json
import logging

from app.core.logging import REDACTED, JsonFormatter, redact
from app.core.security import (
    generate_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    verify_password,
)


def test_password_round_trip_and_wrong_password() -> None:
    hashed = hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert hashed.startswith("$argon2id$")
    assert verify_password("correct horse battery staple", hashed)
    assert not verify_password("wrong password", hashed)


def test_same_password_gets_different_salted_hashes() -> None:
    assert hash_password("same-password") != hash_password("same-password")


def test_verify_password_returns_false_for_garbage_hash_instead_of_raising() -> None:
    assert verify_password("anything", "not-a-real-hash") is False
    assert verify_password("anything", "") is False


def test_fresh_hash_does_not_need_rehash() -> None:
    assert password_needs_rehash(hash_password("pw")) is False


def test_tokens_are_unique_and_long_enough() -> None:
    tokens = {generate_token() for _ in range(200)}
    assert len(tokens) == 200
    assert all(len(t) >= 43 for t in tokens)  # 32 random bytes -> 43 url-safe characters


def test_token_hash_is_deterministic_and_does_not_contain_token() -> None:
    token = generate_token()
    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != hash_token(generate_token())
    assert token not in hash_token(token)
    assert len(hash_token(token)) == 64


def test_redact_masks_sensitive_keys_recursively() -> None:
    data = {
        "user": "a",
        "token": "abc",
        "nested": {"Password": "p", "ok": 1},
        "list": [{"cookie": "c"}],
    }
    assert redact(data) == {
        "user": "a",
        "token": REDACTED,
        "nested": {"Password": REDACTED, "ok": 1},
        "list": [{"cookie": REDACTED}],
    }


def test_json_formatter_redacts_context() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "login attempt", None, None)
    record.context = {"email": "a@example.test", "password": "hunter2"}
    line = JsonFormatter().format(record)
    assert "hunter2" not in line
    assert json.loads(line)["context"]["password"] == REDACTED


# ---- CSRF tokens and password policy -------------------------------------------------------
import pytest  # noqa: E402

from app.core.security import (  # noqa: E402
    derive_csrf_token,
    tokens_match,
    validate_new_password,
)


def test_csrf_token_is_deterministic_per_session_and_secret() -> None:
    a = derive_csrf_token("session-1", "secret")
    assert a == derive_csrf_token("session-1", "secret")
    assert a != derive_csrf_token("session-2", "secret")
    assert a != derive_csrf_token("session-1", "other-secret")
    assert "session-1" not in a


def test_tokens_match_is_exact() -> None:
    assert tokens_match("abc", "abc")
    assert not tokens_match("abc", "abd")
    assert not tokens_match("abc", "")


def test_password_policy_boundaries() -> None:
    validate_new_password("x" * 12)
    validate_new_password("x" * 128)
    for bad in ("x" * 11, "x" * 129):
        with pytest.raises(ValueError):
            validate_new_password(bad)


def test_audit_details_are_redacted_even_if_a_caller_passes_a_secret(db_session) -> None:  # type: ignore[no-untyped-def]
    from app.services.audit import record_audit
    from tests.factories import make_firm

    firm = make_firm(db_session)
    entry = record_audit(
        db_session,
        firm_id=firm.id,
        actor_user_id=None,
        action="x.y",
        actor_type="system",
        details={"password": "hunter2", "nested": {"token": "abc"}, "ok": 1},
    )
    assert "hunter2" not in str(entry.details) and "abc" not in str(entry.details)
    assert entry.details["ok"] == 1
