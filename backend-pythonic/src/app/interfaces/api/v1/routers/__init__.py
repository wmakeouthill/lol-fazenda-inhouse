"""API v1 routers - re-export from parent module."""

from app.interfaces.api.v1.admin_router import router as admin_router
from app.interfaces.api.v1.champion_router import router as champion_router
from app.interfaces.api.v1.config_router import router as config_router
from app.interfaces.api.v1.discord_router import router as discord_router
from app.interfaces.api.v1.draft_router import router as draft_router
from app.interfaces.api.v1.health_router import router as health_router
from app.interfaces.api.v1.history_router import router as history_router
from app.interfaces.api.v1.leaderboard_router import router as leaderboard_router
from app.interfaces.api.v1.lcu_router import router as lcu_router
from app.interfaces.api.v1.logs_router import router as logs_router
from app.interfaces.api.v1.match_router import router as match_router, compat_router as compat_match_router
from app.interfaces.api.v1.player_router import router as player_router
from app.interfaces.api.v1.queue_router import router as queue_router
from app.interfaces.api.v1.settings_router import router as settings_router
from app.interfaces.api.v1.stats_router import router as stats_router
from app.interfaces.api.v1.sync_router import router as sync_router
from app.interfaces.api.v1.riot_router import router as riot_router

__all__ = [
    "admin_router",
    "champion_router",
    "config_router",
    "discord_router",
    "draft_router",
    "health_router",
    "history_router",
    "leaderboard_router",
    "lcu_router",
    "logs_router",
    "match_router",
    "compat_match_router",
    "player_router",
    "queue_router",
    "settings_router",
    "stats_router",
    "sync_router",
    "riot_router",
]
