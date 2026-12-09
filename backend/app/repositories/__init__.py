from __future__ import annotations

from app.repositories.agents import AgentRunRepository, TelegramCommandRepository
from app.repositories.audit import AuditEventRepository
from app.repositories.auth import (
    AuthIdentityRepository,
    OTPChallengeRepository,
    OwnerProfileRepository,
    SessionRepository,
)
from app.repositories.base import BaseRepository
from app.repositories.chat import ConversationRepository, MessageRepository
from app.repositories.documents import (
    ChunkEmbeddingRepository,
    DocumentChunkRepository,
    DocumentRepository,
)
from app.repositories.memory import MemoryRepository
from app.repositories.research import (
    ResearchQueryRepository,
    ResearchResultRepository,
)
from app.repositories.work import (
    JobRepository,
    ProjectRepository,
    TaskEventRepository,
    TaskRepository,
)

__all__ = [
    "AgentRunRepository",
    "AuditEventRepository",
    "AuthIdentityRepository",
    "BaseRepository",
    "ChunkEmbeddingRepository",
    "ConversationRepository",
    "DocumentChunkRepository",
    "DocumentRepository",
    "JobRepository",
    "MemoryRepository",
    "MessageRepository",
    "OTPChallengeRepository",
    "OwnerProfileRepository",
    "ProjectRepository",
    "ResearchQueryRepository",
    "ResearchResultRepository",
    "SessionRepository",
    "TaskEventRepository",
    "TaskRepository",
    "TelegramCommandRepository",
]
