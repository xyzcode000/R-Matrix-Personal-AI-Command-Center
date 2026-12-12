"""Helpers shared by more than one test module."""

from __future__ import annotations

import time

# A document job does extraction, chunking and (in some tests) a real embed
# call, so the window is generous; a healthy run finishes in well under a
# second.
PROCESSING_TIMEOUT_SECONDS = 30.0
POLL_INTERVAL_SECONDS = 0.05
FINAL_DOCUMENT_STATUSES = ("ready", "failed")


def wait_until_processed(client, document_id: int, *, timeout: float | None = None):
    """Poll GET /documents/{id} until its background job finished the document.

    POST /documents/upload now answers 202 while a durable job extracts the
    text. A test that needs the text waits for the real end state instead of
    assuming extraction happened inside the request.
    """
    limit = PROCESSING_TIMEOUT_SECONDS if timeout is None else timeout
    deadline = time.monotonic() + limit

    response = client.get(f"/api/v1/documents/{document_id}")
    while response.json().get("status") not in FINAL_DOCUMENT_STATUSES:
        if time.monotonic() > deadline:
            raise AssertionError(
                f"document {document_id} was still "
                f"{response.json().get('status')!r} after {limit}s"
            )
        time.sleep(POLL_INTERVAL_SECONDS)
        response = client.get(f"/api/v1/documents/{document_id}")
    return response
