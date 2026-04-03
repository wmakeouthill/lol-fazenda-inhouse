"""
Recupera monitoramento de partidas em progresso apos restart do backend.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from app.application.services.game_monitoring_service import GameMonitoringService
from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus
from app.domain.repositories.match_repository import MatchRepository


class MatchMonitoringRecoveryService:
    """Restaura o monitoramento local das partidas em progresso."""

    def __init__(
        self,
        match_repository: MatchRepository,
        monitoring_service: GameMonitoringService,
    ) -> None:
        self._match_repository = match_repository
        self._monitoring_service = monitoring_service

    async def restore_in_progress_matches(self) -> list[dict[str, Any]]:
        """Religa monitoramento local para partidas in_progress persistidas."""
        matches = await self._match_repository.get_by_status(MatchStatus.IN_PROGRESS)
        restored_matches: list[dict[str, Any]] = []

        for match in matches:
            if match.id is None:
                continue

            lcu_game_id = self._resolve_lcu_game_id(match)
            started_at = self._resolve_started_at(match)
            await self._monitoring_service.start_monitoring(
                match.id,
                lcu_game_id=lcu_game_id,
                started_at=started_at,
            )
            restored_matches.append(
                {
                    "match_id": match.id,
                    "lcu_game_id": lcu_game_id,
                    "started_at": started_at.isoformat() if started_at else None,
                }
            )

        return restored_matches

    def _resolve_lcu_game_id(self, match: Match) -> Optional[int]:
        """Resolve o gameId persistido em campos compativeis do match."""
        for candidate in (
            match.riot_game_id,
            (match.pick_ban_data or {}).get("riotGameId"),
            (match.pick_ban_data or {}).get("lcuGameId"),
            (match.lcu_match_data or {}).get("gameId"),
        ):
            resolved = self._coerce_optional_int(candidate)
            if resolved is not None:
                return resolved
        return None

    def _resolve_started_at(self, match: Match) -> Optional[datetime]:
        """Tenta recuperar um started_at aproximado para o monitoramento."""
        for candidate in (
            (match.lcu_match_data or {}).get("gameCreation"),
            (match.pick_ban_data or {}).get("gameCreation"),
            match.created_at,
        ):
            resolved = self._coerce_optional_datetime(candidate)
            if resolved is not None:
                return resolved
        return None

    @staticmethod
    def _coerce_optional_int(value: Any) -> Optional[int]:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    @staticmethod
    def _coerce_optional_datetime(value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            return (
                value
                if value.tzinfo is not None
                else value.replace(tzinfo=timezone.utc)
            )

        if isinstance(value, bool):
            return None

        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 1_000_000_000_000:
                timestamp /= 1000
            return datetime.fromtimestamp(timestamp, tz=timezone.utc)

        if isinstance(value, str):
            stripped = value.strip()
            if stripped:
                try:
                    timestamp = float(stripped)
                except ValueError:
                    return None
                if timestamp > 1_000_000_000_000:
                    timestamp /= 1000
                return datetime.fromtimestamp(timestamp, tz=timezone.utc)

        return None
