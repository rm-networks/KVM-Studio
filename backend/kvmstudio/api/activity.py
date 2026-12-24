"""The activity log and the operations under way (owner only)."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from ..services.activity import Activity
from ..services.tasks import TaskRegistry
from .clone import TaskInfo, task_info

router = APIRouter(tags=["activity"])


class ActivityEntry(BaseModel):
    time: float
    kind: str
    who: str
    target: str
    detail: str
    error: str | None
    message: str


@router.get("/activity")
def latest(request: Request, limit: int = Query(default=500, ge=1, le=2000)) -> list[ActivityEntry]:
    log: Activity = request.app.state.activity
    return [ActivityEntry.model_validate(e, from_attributes=True) for e in log.latest(limit)]


@router.get("/tasks")
def tasks(request: Request) -> list[TaskInfo]:
    """Every operation under way: a window opened again finds them."""
    registry: TaskRegistry = request.app.state.tasks
    return [task_info(t) for t in registry.running()]
