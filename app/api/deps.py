"""
FastAPI Dependency Injection Providers for COD Confirmator V3.0.
Allows clean swapping of repositories, services, and settings during testing and production.
"""
from app.core.config import Settings, settings
from app.db.repositories.chat_repo import ChatRepository
from app.db.repositories.knowledge_repo import KnowledgeRepository
from app.db.repositories.order_repo import OrderRepository
from app.db.session import DatabaseManager, db_manager
from app.services.ai_agent.agent_executor import HybridAIAgentExecutor
from app.services.audio.groq_stt import GroqWhisperSTTService
from app.services.openwa.client import OpenWAClient
from app.services.openwa.media_handler import OpenWAMediaHandler
from app.services.openwa.session_manager import OpenWASessionManager
from app.services.risk.risk_service import RiskService
from app.workers.anti_ghosting_tasks import AntiGhostingWorker
from app.workers.fallback_tasks import FallbackManualCallWorker
from app.workers.throttle_tasks import ThrottleTaskWorker


class ServiceContainer:
    """Centralized service container for FastAPI endpoints."""

    def __init__(self, cfg: Settings = settings, db: DatabaseManager = db_manager):
        self.cfg = cfg
        self.db = db
        self.order_repo = OrderRepository(self.db)
        self.chat_repo = ChatRepository(self.db)
        self.knowledge_repo = KnowledgeRepository(self.db)
        self.openwa_client = OpenWAClient(config=self.cfg)
        self.openwa_session = OpenWASessionManager(config=self.cfg)
        self.openwa_media = OpenWAMediaHandler(config=self.cfg)
        self.groq_stt = GroqWhisperSTTService(config=self.cfg)
        self.agent_executor = HybridAIAgentExecutor(
            config=self.cfg,
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            knowledge_repo=self.knowledge_repo,
        )
        self.throttle_worker = ThrottleTaskWorker(
            config=self.cfg,
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            openwa_client=self.openwa_client,
        )
        self.anti_ghosting_worker = AntiGhostingWorker(
            config=self.cfg,
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            openwa_client=self.openwa_client,
        )
        self.risk_service = RiskService(
            config=self.cfg,
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            throttle_worker=self.throttle_worker,
        )
        self.fallback_worker = FallbackManualCallWorker(
            config=self.cfg,
            order_repo=self.order_repo,
            chat_repo=self.chat_repo,
            risk_service=self.risk_service,
        )


container = ServiceContainer()


def get_container() -> ServiceContainer:
    return container
