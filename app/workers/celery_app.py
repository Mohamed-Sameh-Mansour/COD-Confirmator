"""
Dual-Mode Task Queue Engine (Choice 3C: Celery + Redis for Production & Local In-Memory Queue for Virtual Environment).
Automatically uses Celery if installed and QUEUE_MODE='celery', or falls back to a thread-safe LocalTaskQueue
so the developer can run and test the entire SaaS pipeline inside a local Python venv without installing Redis.
"""
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from app.core.config import Settings, settings
from app.core.logging_config import get_logger, trace_buffer

logger = get_logger("app.workers.celery_app")


class LocalTaskQueue:
    """In-memory task queue with scheduled countdown recording for local Virtual Environment & E2E testing."""

    def __init__(self):
        self.enqueued_tasks: List[Dict[str, Any]] = []
        self._registry: Dict[str, Callable] = {}

    def register_task(self, name: str, func: Callable) -> Callable:
        self._registry[name] = func
        return func

    def enqueue(
        self,
        task_name: str,
        args: tuple = (),
        kwargs: Optional[Dict[str, Any]] = None,
        countdown_seconds: int = 0,
        execute_immediately: bool = True,
    ) -> Dict[str, Any]:
        kwargs = kwargs or {}
        record = {
            "task_id": f"local-task-{len(self.enqueued_tasks) + 1}",
            "task_name": task_name,
            "args": list(args),
            "kwargs": kwargs,
            "countdown_seconds": countdown_seconds,
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
            "status": "QUEUED",
            "result": None,
        }
        self.enqueued_tasks.append(record)
        trace_buffer.record(
            stage="queue_dispatch",
            message=f"Queued task '{task_name}' with countdown={countdown_seconds}s",
            order_id=kwargs.get("order_id") or (args[0] if args else None),
            metadata={"task_id": record["task_id"], "countdown_seconds": countdown_seconds},
        )
        if execute_immediately and task_name in self._registry:
            res = self._registry[task_name](*args, **kwargs)
            record["status"] = "COMPLETED"
            record["result"] = res
        return record

    def clear(self) -> None:
        self.enqueued_tasks.clear()


local_queue = LocalTaskQueue()


def get_celery_or_local_app(cfg: Optional[Settings] = None):
    """Returns a Celery instance if Celery is available and configured, otherwise returns the LocalTaskQueue."""
    c = cfg or settings
    if c.QUEUE_MODE == "celery":
        try:
            from celery import Celery
            celery_instance = Celery(
                "cod_confirmator_worker",
                broker=c.REDIS_URL,
                backend=c.REDIS_URL,
            )
            celery_instance.conf.update(
                task_serializer="json",
                accept_content=["json"],
                result_serializer="json",
                timezone="Africa/Cairo",
                enable_utc=True,
            )
            return celery_instance
        except ImportError:
            logger.warning("Celery package not installed; falling back to LocalTaskQueue.")
    return local_queue
