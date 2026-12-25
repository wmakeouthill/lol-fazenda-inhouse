"""
Retoma a partida que ficou sem cronômetro (uma falha de banco basta para isso).

Olha de 5 em 5 segundos e só age na partida parada em duas passadas seguidas, para
não atravessar uma passagem de etapa que ainda está acontecendo.
"""

from app.application.services.draft_service import get_draft_service
from app.application.services.match_acceptance_service import get_match_acceptance_service
from app.application.services.match_session_recovery_service import (
    MatchSessionRecoveryService,
)
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.tasks.base import BackgroundTask


class MatchRecoveryTask(BackgroundTask):
    def __init__(self, interval_seconds: float = 5.0):
        super().__init__(name="match_recovery", interval_seconds=interval_seconds)
        self._suspects: set[int] = set()

    async def execute(self) -> None:
        async with AsyncSessionLocal() as session:
            recovery = MatchSessionRecoveryService(
                session=session,
                match_repository=SQLAlchemyMatchRepository(session),
                acceptance_service=get_match_acceptance_service(),
                draft_service=get_draft_service(),
            )
            stalled = await recovery.stalled_matches()
            await session.commit()  # solta a conexão antes de agir
            confirmed = stalled & self._suspects
            self._suspects = stalled - confirmed
            if confirmed:
                await recovery.restore_accepting_matches(confirmed)
                await recovery.restore_draft_matches(confirmed)
