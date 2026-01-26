"""
Background Tasks Module

Tarefas de background executadas periodicamente.
"""

from app.infrastructure.tasks.base import BackgroundTask, TaskManager
from app.infrastructure.tasks.champion_refresh_task import ChampionRefreshTask
from app.infrastructure.tasks.cleanup_task import CleanupTask
from app.infrastructure.tasks.draft_timeout_task import DraftTimeoutTask
from app.infrastructure.tasks.game_monitoring_task import GameMonitoringTask
from app.infrastructure.tasks.match_acceptance_timeout_task import MatchAcceptanceTimeoutTask
from app.infrastructure.tasks.queue_broadcast_task import QueueBroadcastTask

__all__ = [
    "BackgroundTask",
    "ChampionRefreshTask",
    "CleanupTask",
    "DraftTimeoutTask",
    "GameMonitoringTask",
    "MatchAcceptanceTimeoutTask",
    "QueueBroadcastTask",
    "TaskManager",
]
