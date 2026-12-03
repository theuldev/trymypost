"""Eventos de progresso das tasks de geração.

O estado da task é gravado no banco (SQLite) e a API o expõe ao frontend via SSE
(Server-Sent Events) lendo esse estado periodicamente; não há broker externo.
"""
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


class TaskCancelledError(Exception):
    """Levantada por _set_task_state quando a task foi cancelada pelo usuário
    durante o processamento. O pipeline deve abortar no próximo limite de
    passo, preservando o status CANCELLED (não virar FAILED nem COMPLETED)."""

    def __init__(self, task_id: str):
        super().__init__(f"Task {task_id} cancelled by user")
        self.task_id = task_id


def build_task_payload(
    task_id: str,
    status,
    current_step: Optional[str] = None,
    progress: int = 0,
    error: Optional[str] = None,
) -> dict:
    if hasattr(status, "value"):
        status = status.value
    return {
        "task_id": task_id,
        "status": status,
        "current_step": current_step,
        "progress": progress,
        "error": error,
    }


async def notify_task_event(db: AsyncSession, payload: dict) -> None:
    """Kept for the pipelines' call sites. With SQLite there is no push channel:
    progress is persisted with the task row and streamed by polling it."""
    return None
