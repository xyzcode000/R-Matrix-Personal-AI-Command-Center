from __future__ import annotations

import re

from app.core.security import (
    generate_otp_code,
    generate_session_token,
    hash_otp,
    hash_password,
    verify_otp,
    verify_password,
)

PASSWORD = "correct-horse-battery-staple"
HASHED_PASSWORD = hash_password(PASSWORD)

OTP = "123456"
HASHED_OTP = hash_otp(OTP)


def test_hash_password_returns_argon2_hash() -> None:
    assert isinstance(HASHED_PASSWORD, str)
    assert HASHED_PASSWORD.startswith("$argon2")


def test_verify_password_accepts_correct_password() -> None:
    assert verify_password(PASSWORD, HASHED_PASSWORD) is True


def test_verify_password_rejects_wrong_password() -> None:
    assert verify_password("not-the-password", HASHED_PASSWORD) is False


def test_generate_session_token_is_64_char_hex() -> None:
    token = generate_session_token()

    assert isinstance(token, str)
    assert len(token) == 64
    assert re.fullmatch(r"[0-9a-f]{64}", token) is not None


def test_generate_session_token_is_unique() -> None:
    tokens = {generate_session_token() for _ in range(100)}

    assert len(tokens) == 100


def test_generate_otp_code_is_six_numeric_chars() -> None:
    code = generate_otp_code()

    assert isinstance(code, str)
    assert len(code) == 6
    assert code.isdigit()


def test_generate_otp_code_stays_in_range() -> None:
    for _ in range(200):
        code = generate_otp_code()
        assert code.isdigit()
        assert 0 <= int(code) <= 999_999


def test_hash_otp_verifies_correct_code() -> None:
    assert verify_otp(OTP, HASHED_OTP) is True


def test_verify_otp_rejects_wrong_code() -> None:
    assert verify_otp("654321", HASHED_OTP) is False
