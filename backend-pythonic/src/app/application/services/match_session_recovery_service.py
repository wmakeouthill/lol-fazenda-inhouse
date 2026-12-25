"""
Recupera sessoes volateis de accepting e draft apos restart do backend.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.draft_service import DraftService
from app.application.services.match_acceptance_service import MatchAcceptanceService
from app.domain.entities.match import Match
from app.domain.entities.match_acceptance import MatchAcceptance
from app.domain.enums.match_status import MatchStatus
from app.domain.repositories.match_repository import MatchRepository


class MatchSessionRecoveryService:
    """Restaura sessoes de aceite e draft a partir do estado persistido."""

    def __init__(
        self,
        session: AsyncSession,
        match_repository: MatchRepository,
        acceptance_service: MatchAcceptanceService,
        draft_service: DraftService,
    ) -> None:
        self._session = session
        self._match_repository = match_repository
        self._acceptance_service = acceptance_service
        self._draft_service = draft_service

    async def restore_accepting_matches(self) -> list[dict[str, Any]]:
        """Reconcilia partidas em ACCEPTING apos restart."""
        self._session.expire_all()
        matches = await self._match_repository.get_by_status(MatchStatus.ACCEPTING)
        restored_matches: list[dict[str, Any]] = []

        for match in matches:
            if match.id is None:
                continue

            player_names = list(match.all_players)
            if not player_names:
                continue

            acceptance_statuses = await self._load_acceptance_statuses(match.id)
            outcome = await self._acceptance_service.restore_session(
                match_id=match.id,
                player_names=player_names,
                player_statuses=acceptance_statuses,
                started_at=self._resolve_acceptance_started_at(match),
                version=int((match.pick_ban_data or {}).get("version") or 0),
                timeout_seconds=self._resolve_acceptance_timeout_seconds(match),
                player_session_ids={
                    entry["summonerName"]: entry["customSessionId"]
                    for entry in match.participants_data or []
                    if entry.get("customSessionId")
                },
            )
            restored_matches.append(
                {
                    "match_id": match.id,
                    "outcome": outcome,
                    "accepted_count": sum(
                        1 for accepted in acceptance_statuses.values() if accepted is True
                    ),
                    "pending_count": sum(
                        1 for player_name in player_names if acceptance_statuses.get(player_name) is None
                    ),
                }
            )

        return restored_matches

    async def restore_draft_matches(self) -> list[dict[str, Any]]:
        """Reidrata drafts ativos apos restart."""
        self._session.expire_all()
        matches = await self._match_repository.get_by_status(MatchStatus.DRAFT)
        restored_matches: list[dict[str, Any]] = []

        for match in matches:
            if match.id is None or not isinstance(match.pick_ban_data, dict):
                continue

            outcome = await self._draft_service.restore_draft(
                match.id,
                match.pick_ban_data,
            )
            if outcome == "skipped":
                continue

            restored_matches.append(
                {
                    "match_id": match.id,
                    "outcome": outcome,
                    "current_index": self._resolve_current_index(match.pick_ban_data),
                }
            )

        return restored_matches

    async def _load_acceptance_statuses(
        self,
        match_id: int,
    ) -> dict[str, Optional[bool]]:
        """Carrega decisoes de aceite persistidas para uma partida."""
        result = await self._session.execute(
            select(MatchAcceptance)
            .where(MatchAcceptance.match_id == match_id)
            .order_by(MatchAcceptance.created_at.asc())
        )
        acceptances = result.scalars().all()
        return {
            acceptance.summoner_name: acceptance.accepted
            for acceptance in acceptances
        }

    def _resolve_acceptance_started_at(self, match: Match) -> Optional[datetime]:
        """Tenta recuperar o inicio real da janela de aceite."""
        candidates = [
            (match.pick_ban_data or {}).get("createdAt"),
            match.created_at,
        ]
        for candidate in candidates:
            resolved = self._coerce_optional_datetime(candidate)
            if resolved is not None:
                return resolved
        return None

    def _resolve_acceptance_timeout_seconds(self, match: Match) -> int:
        """Recupera timeout persistido ou usa o default configurado."""
        timeout = self._coerce_optional_int(
            (match.pick_ban_data or {}).get("timeoutSeconds"),
            self._acceptance_service.default_timeout_seconds,
        )
        return max(1, timeout)

    def _resolve_current_index(self, pick_ban_data: dict[str, Any]) -> int:
        """Recupera o ponteiro atual do draft para logs de startup."""
        for candidate in (
            pick_ban_data.get("currentIndex"),
            pick_ban_data.get("currentAction"),
        ):
            resolved = self._coerce_optional_int(candidate, None)
            if resolved is not None:
                return resolved
        return 0

    @staticmethod
    def _coerce_optional_int(value: Any, default: Optional[int]) -> Optional[int]:
        if isinstance(value, bool):
            return default
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return default
            try:
                return int(float(stripped))
            except ValueError:
                return default
        return default

    @staticmethod
    def _coerce_optional_datetime(value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
        elif isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            try:
                timestamp = float(stripped)
            except ValueError:
                return None
        else:
            return None

        if timestamp > 1_000_000_000_000:
            timestamp /= 1000
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)
