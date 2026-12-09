from __future__ import annotations

import math
from array import array

# numpy is a large compiled wheel and Windows Smart App Control can block the
# DLL load on some machines. The code must work either way, so it is imported
# once here and everything below has a pure-Python counterpart.
try:  # pragma: no cover - which branch runs depends on the machine
    import numpy as _np

    BACKEND = "numpy"
except Exception:  # noqa: BLE001 - a DLL block must not stop search
    _np = None  # type: ignore[assignment]
    BACKEND = "python"


def backend_name() -> str:
    """Which similarity implementation is in use: "numpy" or "python"."""
    return BACKEND


def encode(vector: list[float]) -> tuple[bytes, int]:
    """Pack a vector into little-endian float32 bytes plus its length."""
    values = array("f", (float(value) for value in vector))
    return values.tobytes(), len(values)


def decode(raw: bytes) -> list[float]:
    """Unpack float32 bytes back into a list of floats."""
    values = array("f")
    values.frombytes(raw)
    return values.tolist()


def cosine_scores(query: list[float], candidates: list[list[float]]) -> list[float]:
    """Cosine similarity of one query against many vectors.

    Returns 0.0 for a zero-length or mismatched pair instead of raising, so a
    stale vector can never break a search.
    """
    if not query or not candidates:
        return []

    if _np is not None:
        matrix = _np.asarray(candidates, dtype=_np.float32)
        vector = _np.asarray(query, dtype=_np.float32)
        if matrix.ndim != 2 or matrix.shape[1] != vector.shape[0]:
            return [0.0] * len(candidates)
        norms = _np.linalg.norm(matrix, axis=1) * _np.linalg.norm(vector)
        dots = matrix @ vector
        with _np.errstate(divide="ignore", invalid="ignore"):
            scores = _np.where(norms > 0, dots / norms, 0.0)
        return [float(score) for score in scores]

    query_norm = math.sqrt(sum(value * value for value in query))
    scores: list[float] = []
    for candidate in candidates:
        if len(candidate) != len(query):
            scores.append(0.0)
            continue
        candidate_norm = math.sqrt(sum(value * value for value in candidate))
        if candidate_norm == 0 or query_norm == 0:
            scores.append(0.0)
            continue
        dot = sum(left * right for left, right in zip(query, candidate, strict=False))
        scores.append(dot / (query_norm * candidate_norm))
    return scores
