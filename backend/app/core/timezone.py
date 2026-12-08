from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.errors import ValidationError

# India has observed a fixed +05:30 offset with no DST since 1945, so a fixed
# offset is exact and needs no tzdata (which this environment does not have).
IST_OFFSET = timedelta(hours=5, minutes=30)

IST_LABEL = "IST"
DISPLAY_FORMAT = "%Y-%m-%d %H:%M"

# Accepted IST input shapes. A trailing "IST" label is tolerated and stripped.
_IST_INPUT_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
)

IST_PARSE_ERROR = (
    "Datetime must be an IST string like '2026-12-15 14:30' "
    "(YYYY-MM-DD HH:MM)."
)
UTC_PARSE_ERROR = (
    "Datetime must be a UTC ISO string like '2026-12-15T09:00:00Z' "
    "or '2026-12-15'."
)


def utcnow_naive() -> datetime:
    """Return current UTC time as a naive datetime.

    ``datetime.utcnow()`` is deprecated from Python 3.12, so the same value is
    built from an aware clock and then stripped. SQLite stores naive UTC text,
    and every comparison in this project is naive-to-naive.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive_utc(value: datetime) -> datetime:
    """Normalise an optionally aware datetime to naive UTC."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def to_ist(dt: datetime | None) -> str | None:
    """Convert a naive UTC datetime to an IST display string.

    Format: ``"YYYY-MM-DD HH:MM IST"``. Returns None when there is no value.
    """
    if dt is None:
        return None
    local = _naive_utc(dt) + IST_OFFSET
    return f"{local.strftime(DISPLAY_FORMAT)} {IST_LABEL}"


def _strip_label(text: str) -> str:
    stripped = text.strip()
    if stripped.upper().endswith(IST_LABEL):
        stripped = stripped[: -len(IST_LABEL)].strip()
    return stripped


def from_ist_string(s: str) -> datetime:
    """Parse an IST wall-clock string into a naive UTC datetime.

    Accepts ``"YYYY-MM-DD HH:MM"`` and ``"YYYY-MM-DDTHH:MM"`` (seconds are
    tolerated). Raises ValidationError when the value cannot be parsed.
    """
    text = _strip_label(s or "")
    for fmt in _IST_INPUT_FORMATS:
        try:
            local = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return local - IST_OFFSET
    raise ValidationError(IST_PARSE_ERROR)


def from_utc_string(s: str) -> datetime:
    """Parse a UTC ISO string into a naive UTC datetime.

    Accepts ``"YYYY-MM-DDTHH:MM:SSZ"``, ``"YYYY-MM-DDTHH:MM:SS"``,
    ``"YYYY-MM-DD HH:MM:SS"`` and ``"YYYY-MM-DD"`` (an explicit offset is
    converted to UTC). Raises ValidationError when the value cannot be parsed.
    """
    text = (s or "").strip()
    if not text:
        raise ValidationError(UTC_PARSE_ERROR)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(UTC_PARSE_ERROR) from exc
    return _naive_utc(parsed)


def is_past(dt: datetime | None) -> bool:
    """True when ``dt`` is strictly before now (naive UTC comparison).

    A missing datetime is not a past datetime.
    """
    if dt is None:
        return False
    return _naive_utc(dt) < utcnow_naive()
