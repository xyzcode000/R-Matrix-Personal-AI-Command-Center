from __future__ import annotations

import pytest

from app.services.documents import vectors


def test_encode_decode_round_trip() -> None:
    raw, dim = vectors.encode([0.5, -0.25, 1.0])

    assert dim == 3
    assert len(raw) == 12
    assert vectors.decode(raw) == pytest.approx([0.5, -0.25, 1.0])


def test_cosine_scores_identical_vectors_is_one() -> None:
    scores = vectors.cosine_scores([1.0, 0.0], [[1.0, 0.0], [0.0, 1.0]])

    assert scores[0] == pytest.approx(1.0)
    assert scores[1] == pytest.approx(0.0)


def test_cosine_scores_zero_vector_is_zero() -> None:
    assert vectors.cosine_scores([0.0, 0.0], [[1.0, 0.0]]) == [0.0]


def test_cosine_scores_length_mismatch_is_zero() -> None:
    assert vectors.cosine_scores([1.0, 0.0], [[1.0, 0.0, 0.0]]) == [0.0]


def test_cosine_scores_empty_input() -> None:
    assert vectors.cosine_scores([], [[1.0]]) == []
    assert vectors.cosine_scores([1.0], []) == []


def test_backend_is_numpy_or_python() -> None:
    assert vectors.backend_name() in {"numpy", "python"}
