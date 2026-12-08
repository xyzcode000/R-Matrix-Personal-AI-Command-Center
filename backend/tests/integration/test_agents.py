from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import NotFoundError, ValidationError
from app.models import AgentRun, OTPChallenge, Task, TelegramCommand
from app.repositories.agents import AgentRunRepository, TelegramCommandRepository
from app.services.agents import registry as registry_module
from app.services.agents.orchestrator import AgentOrchestrator
from app.services.ai import tools
from app.services.auth.auth_service import hash_otp
from app.services.remote import telegram_handler as telegram_module
from app.services.remote.telegram_handler import TelegramCommandHandler

TEST_USERNAME = "owner"
TEST_PASSWORD = "test-owner-password-2026"
OTP_CODE = "135790"
WEBHOOK_SECRET = "m8-test-webhook-secret-0123456789"

AGENTS_URL = "/api/v1/agents"
RUNS_URL = "/api/v1/agents/runs"
TASKS_URL = "/api/v1/tasks"
WEBHOOK_URL = "/api/v1/telegram/webhook"

OWNER_TELEGRAM_USER_ID = "777000111"
OTHER_TELEGRAM_USER_ID = "888000222"

NEW_TOOL_NAMES = (
    "search_documents",
    "web_search",
    "create_task",
    "list_tasks",
    "complete_task",
    "list_projects",
    "recent_memory",
)

EXPECTED_AGENTS = {
    "document_intelligence",
    "web_intelligence",
    "task_manager",
    "daily_summary",
}

COMMAND_NAMES = ("/today", "/tasks", "/deadlines", "/projects", "/summary", "/help")


# --------------------------------------------------------------------------
# Fixtures and helpers
# --------------------------------------------------------------------------


@pytest.fixture
def auth_client(client, owner, session_factory):
    login = client.post(
        "/api/v1/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    assert login.status_code == 200
    challenge_id = login.json()["challenge_id"]

    async def _set_known_code() -> None:
        async with session_factory() as session:
            result = await session.execute(
                select(OTPChallenge).order_by(OTPChallenge.id.desc()).limit(1)
            )
            challenge = result.scalars().first()
            challenge.hashed_code = hash_otp(OTP_CODE)
            await session.commit()

    asyncio.run(_set_known_code())

    verified = client.post(
        "/api/v1/auth/verify-otp",
        json={"challenge_id": challenge_id, "otp_code": OTP_CODE},
    )
    assert verified.status_code == 200
    return client


def run_with_session(
    session_factory: async_sessionmaker[AsyncSession], coroutine_function
):
    """Run a coroutine that needs one database session, then close it."""

    async def _runner():
        async with session_factory() as session:
            return await coroutine_function(session)

    return asyncio.run(_runner())


async def _always_ok_handler(
    db_session=None,
    owner_id=None,
    run_id=None,
    tool_caller=None,
    **input_data,
) -> dict:
    return {
        "success": True,
        "result": {"answer": "ok", "run": run_id},
        "steps": [{"step": 1, "tool": None, "status": "ok"}],
    }


async def _exploding_handler(
    db_session=None,
    owner_id=None,
    run_id=None,
    tool_caller=None,
    **input_data,
) -> dict:
    raise RuntimeError("handler exploded")


@pytest.fixture
def temp_agents():
    """Register throwaway agents and remove them afterwards."""
    created: list[str] = []

    def _make(name: str, handler, requires_approval: bool = False) -> str:
        registry_module.register_agent(
            name=name,
            description="Test agent.",
            input_schema={"type": "object", "properties": {}, "required": []},
            allowed_tools=[],
            handler=handler,
            requires_approval=requires_approval,
        )
        created.append(name)
        return name

    yield _make

    for name in created:
        registry_module.AGENT_REGISTRY.pop(name, None)


@pytest.fixture
def telegram_owner(monkeypatch):
    """Configure the handler as if the owner had set Telegram up."""
    monkeypatch.setattr(telegram_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(
        telegram_module.settings, "telegram_owner_user_id", OWNER_TELEGRAM_USER_ID
    )
    monkeypatch.setattr(telegram_module.settings, "telegram_owner_chat_id", "")
    return OWNER_TELEGRAM_USER_ID


def _update(user_id: str, text: str, chat_id: str | None = None) -> dict:
    return {
        "update_id": 1001,
        "message": {
            "message_id": 5,
            "from": {"id": int(user_id), "is_bot": False, "first_name": "Owner"},
            "chat": {"id": int(chat_id or user_id), "type": "private"},
            "date": 1796000000,
            "text": text,
        },
    }


# --------------------------------------------------------------------------
# Agent registry (no database)
# --------------------------------------------------------------------------


def test_register_agent_adds_to_registry() -> None:
    name = "registry_unit_agent"

    async def handler(**_: object) -> dict:  # pragma: no cover - never called
        return {"success": True, "result": {}, "steps": []}

    try:
        registry_module.register_agent(
            name=name,
            description="Unit test agent.",
            input_schema={"type": "object", "properties": {}, "required": []},
            allowed_tools=["get_current_time"],
            handler=handler,
        )
        assert name in registry_module.AGENT_REGISTRY
        assert registry_module.get_agent(name)["handler"] is handler
    finally:
        registry_module.AGENT_REGISTRY.pop(name, None)


def test_list_agents_returns_the_four_registered_agents() -> None:
    names = {agent["name"] for agent in registry_module.list_agents()}
    assert names == EXPECTED_AGENTS


def test_get_agent_returns_the_correct_definition() -> None:
    agent = registry_module.get_agent("task_manager")
    assert agent is not None
    assert agent["requires_approval"] is True
    assert agent["allowed_tools"] == ["create_task", "list_tasks", "complete_task"]
    assert callable(agent["handler"])


def test_get_agent_returns_none_when_unknown() -> None:
    assert registry_module.get_agent("does_not_exist") is None


def test_registering_a_duplicate_name_raises() -> None:
    async def handler(**_: object) -> dict:  # pragma: no cover - never called
        return {"success": True, "result": {}, "steps": []}

    with pytest.raises(ValueError):
        registry_module.register_agent(
            name="daily_summary",
            description="Duplicate.",
            input_schema={},
            allowed_tools=["list_tasks"],
            handler=handler,
        )


def test_registering_an_unknown_tool_raises() -> None:
    async def handler(**_: object) -> dict:  # pragma: no cover - never called
        return {"success": True, "result": {}, "steps": []}

    with pytest.raises(ValueError):
        registry_module.register_agent(
            name="bad_tool_agent",
            description="Declares a tool that does not exist.",
            input_schema={},
            allowed_tools=["definitely_not_a_tool"],
            handler=handler,
        )


def test_handler_is_not_exposed_in_list_agents() -> None:
    agents = registry_module.list_agents()
    assert len(agents) == 4
    for agent in agents:
        assert "handler" not in agent
        assert set(agent) == {
            "name",
            "description",
            "allowed_tools",
            "requires_approval",
        }


# --------------------------------------------------------------------------
# Tool registration (no database)
# --------------------------------------------------------------------------


def test_all_seven_new_tools_are_registered() -> None:
    for name in NEW_TOOL_NAMES:
        assert name in tools.TOOL_REGISTRY, name
    # The M3 tool is still there beside them.
    assert "get_current_time" in tools.TOOL_REGISTRY
    assert len(tools.TOOL_REGISTRY) == 8


def test_get_tool_schemas_uses_ollama_format_for_each_new_tool() -> None:
    schemas = {schema["function"]["name"]: schema for schema in tools.get_tool_schemas()}
    for name in NEW_TOOL_NAMES:
        schema = schemas[name]
        assert schema["type"] == "function"
        assert schema["function"]["name"] == name
        assert schema["function"]["description"]
        assert schema["function"]["parameters"]["type"] == "object"
        assert isinstance(schema["function"]["parameters"]["properties"], dict)


def test_execute_tool_without_context_returns_an_error_dict() -> None:
    result = asyncio.run(tools.execute_tool("search_documents", {"query": "test"}))
    assert isinstance(result, dict)
    # Without an owner context the tool refuses instead of touching the DB.
    assert isinstance(result["result"], dict)
    assert result["result"]["error"]
    assert result["result"]["results"] == []


def test_execute_tool_rejects_an_unknown_tool() -> None:
    assert asyncio.run(tools.execute_tool("nope_tool", {})) == {
        "result": None,
        "error": "Unknown tool.",
    }


def test_get_current_time_still_works() -> None:
    result = asyncio.run(tools.execute_tool("get_current_time", {}))
    assert result["error"] is None
    assert "datetime" in result["result"]


# --------------------------------------------------------------------------
# Orchestrator (database, monkeypatched handlers)
# --------------------------------------------------------------------------


def test_run_creates_an_agent_run_row(
    session_factory, owner, temp_agents
) -> None:
    name = temp_agents("unit_ok_agent", _always_ok_handler)

    async def _scenario(session: AsyncSession) -> AgentRun:
        return await AgentOrchestrator().run(
            session, owner.id, name, {"topic": "x"}
        )

    agent_run = run_with_session(session_factory, _scenario)
    assert agent_run.id is not None
    assert agent_run.owner_id == owner.id
    assert agent_run.agent_name == name
    assert agent_run.source == "api"

    async def _stored(session: AsyncSession) -> AgentRun | None:
        return await AgentRunRepository().get_by_id_and_owner(
            session, agent_run.id, owner.id
        )

    assert run_with_session(session_factory, _stored) is not None


def test_run_completes_on_handler_success(session_factory, owner, temp_agents) -> None:
    name = temp_agents("unit_complete_agent", _always_ok_handler)

    async def _scenario(session: AsyncSession) -> AgentRun:
        return await AgentOrchestrator().run(session, owner.id, name, {})

    agent_run = run_with_session(session_factory, _scenario)
    assert agent_run.status == "completed"
    assert agent_run.started_at is not None
    assert agent_run.finished_at is not None
    assert agent_run.error_message is None
    assert json.loads(agent_run.result_data)["answer"] == "ok"
    steps = json.loads(agent_run.steps_log)
    assert steps == [{"step": 1, "tool": None, "status": "ok"}]


def test_run_fails_on_handler_exception(session_factory, owner, temp_agents) -> None:
    name = temp_agents("unit_broken_agent", _exploding_handler)

    async def _scenario(session: AsyncSession) -> AgentRun:
        return await AgentOrchestrator().run(session, owner.id, name, {})

    agent_run = run_with_session(session_factory, _scenario)
    assert agent_run.status == "failed"
    assert "handler exploded" in (agent_run.error_message or "")
    assert agent_run.finished_at is not None


def test_run_pauses_for_approval_without_confirm(
    session_factory, owner, temp_agents
) -> None:
    name = temp_agents(
        "unit_approval_agent", _always_ok_handler, requires_approval=True
    )

    async def _scenario(session: AsyncSession) -> AgentRun:
        return await AgentOrchestrator().run(session, owner.id, name, {})

    agent_run = run_with_session(session_factory, _scenario)
    assert agent_run.status == "awaiting_approval"
    # The handler never ran, so nothing consequential happened yet.
    assert agent_run.result_data is None
    assert agent_run.finished_at is None


def test_run_executes_after_confirm(session_factory, owner, temp_agents) -> None:
    name = temp_agents(
        "unit_confirm_agent", _always_ok_handler, requires_approval=True
    )

    async def _scenario(session: AsyncSession) -> AgentRun:
        return await AgentOrchestrator().run(
            session, owner.id, name, {}, confirm=True
        )

    agent_run = run_with_session(session_factory, _scenario)
    assert agent_run.status == "completed"
    assert json.loads(agent_run.result_data)["answer"] == "ok"


def test_run_with_unknown_agent_raises_not_found(session_factory, owner) -> None:
    async def _scenario(session: AsyncSession) -> AgentRun:
        return await AgentOrchestrator().run(
            session, owner.id, "no_such_agent", {}
        )

    with pytest.raises(NotFoundError):
        run_with_session(session_factory, _scenario)


def test_cancel_sets_status_cancelled(session_factory, owner, temp_agents) -> None:
    name = temp_agents(
        "unit_cancel_agent", _always_ok_handler, requires_approval=True
    )

    async def _scenario(session: AsyncSession) -> tuple[str, AgentRun]:
        agent_run = await AgentOrchestrator().run(session, owner.id, name, {})
        # Read the status now: cancel mutates the same ORM object.
        status_before_cancel = agent_run.status
        cancelled = await AgentOrchestrator().cancel(
            session, agent_run.id, owner.id
        )
        return status_before_cancel, cancelled

    status_before_cancel, cancelled = run_with_session(session_factory, _scenario)
    assert status_before_cancel == "awaiting_approval"
    assert cancelled.status == "cancelled"
    assert cancelled.cancelled_at is not None


def test_cancel_on_finished_run_raises_validation_error(
    session_factory, owner, temp_agents
) -> None:
    name = temp_agents("unit_finished_agent", _always_ok_handler)

    async def _scenario(session: AsyncSession) -> AgentRun:
        agent_run = await AgentOrchestrator().run(session, owner.id, name, {})
        return await AgentOrchestrator().cancel(session, agent_run.id, owner.id)

    with pytest.raises(ValidationError):
        run_with_session(session_factory, _scenario)


def test_cancel_of_another_owners_run_raises_not_found(
    session_factory, owner, temp_agents
) -> None:
    name = temp_agents(
        "unit_foreign_agent", _always_ok_handler, requires_approval=True
    )

    async def _scenario(session: AsyncSession) -> AgentRun:
        agent_run = await AgentOrchestrator().run(session, owner.id, name, {})
        return await AgentOrchestrator().cancel(
            session, agent_run.id, owner.id + 999
        )

    with pytest.raises(NotFoundError):
        run_with_session(session_factory, _scenario)


# --------------------------------------------------------------------------
# Telegram command handler (no real Telegram)
# --------------------------------------------------------------------------


def test_wrong_user_id_is_denied_and_recorded(
    session_factory, owner, telegram_owner
) -> None:
    async def _scenario(session: AsyncSession) -> tuple[str, list[TelegramCommand]]:
        response = await TelegramCommandHandler().handle_update(
            _update(OTHER_TELEGRAM_USER_ID, "/help"), session
        )
        rows = await TelegramCommandRepository().get_by_chat(
            session, OTHER_TELEGRAM_USER_ID
        )
        return response, rows

    response, rows = run_with_session(session_factory, _scenario)
    assert response == "Unauthorized."
    assert len(rows) == 1
    assert rows[0].status == "denied"
    assert rows[0].command == "/help"


def test_denied_response_never_reveals_the_owner_id(
    session_factory, owner, telegram_owner
) -> None:
    async def _scenario(session: AsyncSession) -> str:
        return await TelegramCommandHandler().handle_update(
            _update(OTHER_TELEGRAM_USER_ID, "/today"), session
        )

    response = run_with_session(session_factory, _scenario)
    assert OWNER_TELEGRAM_USER_ID not in response
    assert response.strip() == "Unauthorized."


def test_owner_send_is_denied_when_no_owner_id_is_configured(
    session_factory, owner, monkeypatch
) -> None:
    monkeypatch.setattr(telegram_module.settings, "telegram_owner_user_id", "")
    monkeypatch.setattr(telegram_module.settings, "telegram_owner_chat_id", "")

    async def _scenario(session: AsyncSession) -> str:
        return await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/help"), session
        )

    assert run_with_session(session_factory, _scenario) == "Unauthorized."


def test_non_command_message_returns_empty_string(
    session_factory, owner, telegram_owner
) -> None:
    async def _scenario(session: AsyncSession) -> tuple[str, list[TelegramCommand]]:
        response = await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "just chatting"), session
        )
        rows = await TelegramCommandRepository().get_by_chat(
            session, OWNER_TELEGRAM_USER_ID
        )
        return response, rows

    response, rows = run_with_session(session_factory, _scenario)
    assert response == ""
    assert rows == []


def test_non_text_update_is_ignored(session_factory, owner, telegram_owner) -> None:
    async def _scenario(session: AsyncSession) -> str:
        return await TelegramCommandHandler().handle_update(
            {"update_id": 1, "edited_message": {"text": "/help"}}, session
        )

    assert run_with_session(session_factory, _scenario) == ""


def test_help_lists_every_command(session_factory, owner, telegram_owner) -> None:
    async def _scenario(session: AsyncSession) -> str:
        return await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/help"), session
        )

    response = run_with_session(session_factory, _scenario)
    for command in COMMAND_NAMES:
        assert command in response


def test_tasks_command_lists_pending_tasks(
    auth_client, session_factory, owner, telegram_owner
) -> None:
    created = auth_client.post(
        TASKS_URL, json={"title": "M8 telegram task", "priority": "high"}
    )
    assert created.status_code == 200

    async def _scenario(session: AsyncSession) -> str:
        return await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/tasks"), session
        )

    response = run_with_session(session_factory, _scenario)
    assert "M8 telegram task" in response
    assert "Pending tasks" in response


def test_unsupported_command_is_rejected(
    session_factory, owner, telegram_owner
) -> None:
    async def _scenario(session: AsyncSession) -> tuple[str, list[TelegramCommand]]:
        response = await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/reboot now"), session
        )
        rows = await TelegramCommandRepository().get_by_chat(
            session, OWNER_TELEGRAM_USER_ID
        )
        return response, rows

    response, rows = run_with_session(session_factory, _scenario)
    assert response == "Unknown command. Send /help for available commands."
    assert rows[0].command == "/reboot"
    assert rows[0].args == "now"


def test_every_command_attempt_is_recorded(
    session_factory, owner, telegram_owner
) -> None:
    async def _scenario(session: AsyncSession) -> list[TelegramCommand]:
        handler = TelegramCommandHandler()
        for text in ("/help", "/projects", "/nope"):
            await handler.handle_update(_update(OWNER_TELEGRAM_USER_ID, text), session)
        return await TelegramCommandRepository().get_by_chat(
            session, OWNER_TELEGRAM_USER_ID
        )

    rows = run_with_session(session_factory, _scenario)
    assert len(rows) == 3
    assert {row.status for row in rows} == {"processed"}


def test_verified_owner_gets_a_real_response(
    auth_client, session_factory, owner, telegram_owner
) -> None:
    auth_client.post(TASKS_URL, json={"title": "Today task for telegram"})

    async def _scenario(session: AsyncSession) -> tuple[str, list[TelegramCommand]]:
        response = await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/today"), session
        )
        rows = await TelegramCommandRepository().get_by_chat(
            session, OWNER_TELEGRAM_USER_ID
        )
        return response, rows

    response, rows = run_with_session(session_factory, _scenario)
    assert response != "Unauthorized."
    assert "Today" in response
    assert rows[0].status == "processed"
    assert rows[0].owner_id == owner.id
    assert rows[0].response_text


def test_projects_and_deadlines_commands_answer(
    auth_client, session_factory, owner, telegram_owner
) -> None:
    auth_client.post("/api/v1/projects", json={"name": "M8 projects"})

    async def _scenario(session: AsyncSession) -> tuple[str, str]:
        handler = TelegramCommandHandler()
        projects = await handler.handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/projects"), session
        )
        deadlines = await handler.handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/deadlines"), session
        )
        return projects, deadlines

    projects, deadlines = run_with_session(session_factory, _scenario)
    assert "M8 projects" in projects
    assert "Deadlines" in deadlines


def test_summary_command_runs_the_daily_summary_agent(
    session_factory, owner, telegram_owner
) -> None:
    async def _scenario(session: AsyncSession) -> str:
        return await TelegramCommandHandler().handle_update(
            _update(OWNER_TELEGRAM_USER_ID, "/summary"), session
        )

    response = run_with_session(session_factory, _scenario)
    assert "Daily summary" in response


# --------------------------------------------------------------------------
# Webhook route
# --------------------------------------------------------------------------


def _patch_webhook(monkeypatch, secret: str) -> None:
    from app.api.v1 import telegram as telegram_api_module

    monkeypatch.setattr(
        telegram_api_module.settings, "telegram_webhook_secret", secret
    )
    monkeypatch.setattr(telegram_module.settings, "telegram_bot_token", "")
    monkeypatch.setattr(
        telegram_module.settings, "telegram_owner_user_id", OWNER_TELEGRAM_USER_ID
    )


def test_webhook_without_secret_header_is_forbidden(client, monkeypatch) -> None:
    _patch_webhook(monkeypatch, WEBHOOK_SECRET)
    response = client.post(
        WEBHOOK_URL, json=_update(OWNER_TELEGRAM_USER_ID, "/help")
    )
    assert response.status_code == 403


def test_webhook_with_wrong_secret_is_forbidden(client, monkeypatch) -> None:
    _patch_webhook(monkeypatch, WEBHOOK_SECRET)
    response = client.post(
        WEBHOOK_URL,
        json=_update(OWNER_TELEGRAM_USER_ID, "/help"),
        headers={"X-Telegram-Bot-Api-Secret-Token": "not-the-secret"},
    )
    assert response.status_code == 403


def test_webhook_is_forbidden_when_no_secret_is_configured(
    client, monkeypatch
) -> None:
    _patch_webhook(monkeypatch, "")
    response = client.post(
        WEBHOOK_URL,
        json=_update(OWNER_TELEGRAM_USER_ID, "/help"),
        headers={"X-Telegram-Bot-Api-Secret-Token": ""},
    )
    assert response.status_code == 403


def test_webhook_with_correct_secret_returns_200(client, monkeypatch, owner) -> None:
    _patch_webhook(monkeypatch, WEBHOOK_SECRET)
    response = client.post(
        WEBHOOK_URL,
        json=_update(OWNER_TELEGRAM_USER_ID, "/help"),
        headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_webhook_returns_200_for_a_non_command(
    client, monkeypatch, owner, session_factory
) -> None:
    _patch_webhook(monkeypatch, WEBHOOK_SECRET)
    response = client.post(
        WEBHOOK_URL,
        json=_update(OWNER_TELEGRAM_USER_ID, "hello there"),
        headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
    )
    assert response.status_code == 200


# --------------------------------------------------------------------------
# Agent routes
# --------------------------------------------------------------------------


def test_agents_route_lists_registered_agents(auth_client) -> None:
    response = auth_client.get(AGENTS_URL)
    assert response.status_code == 200
    body = response.json()
    assert {agent["name"] for agent in body} == EXPECTED_AGENTS
    for agent in body:
        assert "handler" not in agent


def test_agents_route_requires_authentication(client) -> None:
    assert client.get(AGENTS_URL).status_code == 401
    assert client.get(RUNS_URL).status_code == 401
    assert client.post("/api/v1/agents/daily_summary/run", json={}).status_code == 401


def test_run_endpoint_returns_an_agent_run(auth_client) -> None:
    response = auth_client.post(
        "/api/v1/agents/daily_summary/run", json={"input": {}}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["agent_name"] == "daily_summary"
    assert body["status"] == "completed"
    assert body["source"] == "api"
    assert body["id"] > 0
    # Input content is never echoed back.
    assert "input_data" not in body


def test_run_endpoint_returns_404_for_an_unknown_agent(auth_client) -> None:
    response = auth_client.post("/api/v1/agents/nope/run", json={"input": {}})
    assert response.status_code == 404


def test_document_agent_answers_without_documents(auth_client) -> None:
    response = auth_client.post(
        "/api/v1/agents/document_intelligence/run",
        json={"input": {"query": "anything"}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result"]["match_count"] == 0


def test_runs_list_and_detail_include_the_result(auth_client) -> None:
    created = auth_client.post(
        "/api/v1/agents/daily_summary/run", json={"input": {}}
    )
    run_id = created.json()["id"]

    listing = auth_client.get(RUNS_URL)
    assert listing.status_code == 200
    assert any(row["id"] == run_id for row in listing.json())

    detail = auth_client.get(f"{RUNS_URL}/{run_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == run_id
    assert "result" in body
    assert "steps" in body
    assert body["started_at_ist"].endswith("IST")


def test_runs_detail_returns_404_for_another_owner(auth_client) -> None:
    assert auth_client.get(f"{RUNS_URL}/999999").status_code == 404


def test_task_manager_run_awaits_approval_and_can_be_cancelled(auth_client) -> None:
    created = auth_client.post(
        "/api/v1/agents/task_manager/run",
        json={"input": {"title": "Test M8 agent task", "priority": "high"}},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["status"] == "awaiting_approval"
    run_id = body["id"]

    # Nothing was created: the run is still waiting for confirmation.
    assert auth_client.get(TASKS_URL).json() == []

    cancelled = auth_client.post(f"{RUNS_URL}/{run_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    cancelled_body = cancelled.json()
    assert cancelled_body["status"] == "cancelled"
    assert cancelled_body["cancelled_at_ist"].endswith("IST")


def test_confirmed_task_manager_run_creates_a_task(auth_client) -> None:
    response = auth_client.post(
        "/api/v1/agents/task_manager/run",
        json={
            "input": {"title": "Confirmed M8 task", "priority": "high"},
            "confirm": True,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    tasks = auth_client.get(TASKS_URL).json()
    assert [task["title"] for task in tasks] == ["Confirmed M8 task"]


def test_cancelling_a_finished_run_is_rejected(auth_client) -> None:
    created = auth_client.post(
        "/api/v1/agents/daily_summary/run", json={"input": {}}
    )
    run_id = created.json()["id"]
    response = auth_client.post(f"{RUNS_URL}/{run_id}/cancel")
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "Cannot cancel a finished run."


def test_agent_run_persists_for_a_fresh_session(
    auth_client, session_factory, owner
) -> None:
    created = auth_client.post(
        "/api/v1/agents/daily_summary/run", json={"input": {}}
    )
    run_id = created.json()["id"]

    async def _scenario(session: AsyncSession) -> AgentRun | None:
        return await AgentRunRepository().get_by_id_and_owner(
            session, run_id, owner.id
        )

    stored = run_with_session(session_factory, _scenario)
    assert stored is not None
    assert stored.status == "completed"


def test_task_rows_are_untouched_by_a_waiting_run(
    auth_client, session_factory
) -> None:
    auth_client.post(
        "/api/v1/agents/task_manager/run",
        json={"input": {"title": "Never created"}},
    )

    async def _scenario(session: AsyncSession) -> int:
        result = await session.execute(select(Task))
        return len(list(result.scalars().all()))

    assert run_with_session(session_factory, _scenario) == 0
