"""Temporary M4 live verification (deleted after the run)."""

from __future__ import annotations

import json
import re
import time

import httpx

BASE = "http://127.0.0.1:8000"
LOG = "_m4_server.log"
USERNAME = "rahil"
PASSWORD = "rmatrix-local-dev-2026-secure"


def read_otp(challenge_id: int) -> str:
    pattern = re.compile(
        rf"\[DEV ONLY\] OTP for challenge {challenge_id}: (\d{{6}})"
    )
    for _ in range(75):
        try:
            text = open(LOG, encoding="utf-8", errors="replace").read()
        except FileNotFoundError:
            text = ""
        match = pattern.search(text)
        if match:
            return match.group(1)
        time.sleep(0.2)
    raise SystemExit(f"OTP for challenge {challenge_id} not found in {LOG}")


def show(label: str, response: httpx.Response) -> None:
    print(f"\n=== {label} -> HTTP {response.status_code}")
    try:
        print(json.dumps(response.json(), indent=2, ensure_ascii=False))
    except ValueError:
        print(response.text[:2000])


with httpx.Client(base_url=BASE, timeout=240.0) as client:
    show("GET /api/v1/health", client.get("/api/v1/health"))

    login = client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    show("POST /api/v1/auth/login", login)
    challenge_id = login.json()["challenge_id"]

    otp = read_otp(challenge_id)
    show(
        "POST /api/v1/auth/verify-otp",
        client.post(
            "/api/v1/auth/verify-otp",
            json={"challenge_id": challenge_id, "otp_code": otp},
        ),
    )
    show("GET /api/v1/auth/session", client.get("/api/v1/auth/session"))

    manual = client.post(
        "/api/v1/memory",
        json={
            "content": "Rahil is a first-year B.Tech CSE student at SSTC Bhilai.",
            "category": "profile",
            "confidence": 1.0,
        },
    )
    show("POST /api/v1/memory (manual)", manual)

    conversation = client.post(
        "/api/v1/conversations", json={"title": "M4 memory check"}
    )
    show("POST /api/v1/conversations", conversation)
    conversation_id = conversation.json()["id"]

    show(
        "POST /api/v1/conversations/{id}/chat 'What do you know about me?'",
        client.post(
            f"/api/v1/conversations/{conversation_id}/chat",
            json={"message": "What do you know about me?", "stream": False},
        ),
    )

    pending = client.get("/api/v1/memory/pending")
    show("GET /api/v1/memory/pending", pending)
    pending_ids = [row["id"] for row in pending.json()]

    if pending_ids:
        show(
            f"PATCH /api/v1/memory/{pending_ids[0]}/approve",
            client.patch(f"/api/v1/memory/{pending_ids[0]}/approve"),
        )
    else:
        print("\n=== PATCH approve: skipped (0 pending candidates)")

    show(
        "GET /api/v1/memory/search?q=student",
        client.get("/api/v1/memory/search", params={"q": "student"}),
    )

    show(
        "GET /api/v1/memory",
        client.get("/api/v1/memory", params={"limit": 20}),
    )

    # Extra evidence: a query whose keywords appear in the stored fact.
    show(
        "POST chat 'Tell me about the SSTC student.' (memory injection check)",
        client.post(
            f"/api/v1/conversations/{conversation_id}/chat",
            json={
                "message": "Tell me about the SSTC student.",
                "stream": False,
            },
        ),
    )

    show("POST /api/v1/auth/logout", client.post("/api/v1/auth/logout"))
