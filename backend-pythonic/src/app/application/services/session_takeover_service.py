"""
Reabrir o app no mesmo PC assume a vaga (RF7), e a conta que saiu do LoL deixa a fila.

A vaga do jogador está em até três lugares: a partida ativa, a fila e o aceite
em memória. A sessão nova só entra se for da mesma instalação e do mesmo nome.
"""

from contextlib import suppress
from copy import deepcopy

from sqlalchemy import func, select, update

from app.application.services.draft_persistence_service import DraftPersistenceService
from app.application.services.queue_service import QueueService, publish_queue_events
from app.application.services.session_ownership_service import (
    find_player_custom_session_id,
    rebind_session,
)
from app.domain.entities.match import Match
from app.domain.entities.queue_player import QueuePlayer
from app.domain.exceptions import PlayerNotInQueueError
from app.domain.names import clean_name
from app.domain.session_identity import installation_of, same_installation
from app.infrastructure.cache.concurrency import DistributedLock
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)


async def take_over_session(summoner_name: str, session_id: str) -> bool:
    """Passa a vaga do jogador para `session_id`. False se ela é de outra instalação."""
    # espera a formação em curso: ela leu a fila com a sessão antiga
    async with DistributedLock("formation").acquire():
        left = await _leave_other_accounts(summoner_name, session_id)
        taken = await _take_over(summoner_name, session_id)
    if left:
        await publish_queue_events(summoner_name=left[0], state=left[1])
    return taken


async def _leave_other_accounts(summoner_name: str, session_id: str):
    """O LoL deste PC trocou de conta: a antiga sai da fila, ninguém aceitaria por ela (E138)."""
    installation = installation_of(session_id)
    if not installation:
        return None
    async with AsyncSessionLocal() as db:
        others = (
            await db.execute(
                select(QueuePlayer.summoner_name, QueuePlayer.custom_session_id).where(
                    QueuePlayer.custom_session_id.contains(
                        f"__{installation}__", autoescape=True
                    ),
                    func.lower(QueuePlayer.summoner_name)
                    != func.lower(clean_name(summoner_name)),
                )
            )
        ).all()
    if not others:
        return None
    async with AsyncSessionLocal() as db:
        service = QueueService(
            SQLAlchemyPlayerRepository(db), SQLAlchemyQueuePlayerRepository(db)
        )
        for name, old_session in others:
            # já fora da fila: saiu entre a leitura e aqui, ou o registro estava inativo
            with suppress(PlayerNotInQueueError):
                await service.leave_queue(name, custom_session_id=old_session)
        state = await service.get_queue_state()
    return others[0][0], state


async def _take_over(summoner_name: str, session_id: str) -> bool:
    async with AsyncSessionLocal() as db:
        found = await SQLAlchemyMatchRepository(db).get_current_match_for_player(summoner_name)
        if found:
            # travada: draft e confirmação regravam o mesmo pick_ban_data
            match = await db.get(Match, found.id, with_for_update=True, populate_existing=True)
            source = {
                "pick_ban_data": deepcopy(match.pick_ban_data),
                "participants_data": deepcopy(match.participants_data),
            }
            current = find_player_custom_session_id(source, summoner_name)
            if current and current != session_id:
                if not rebind_session(source, summoner_name, session_id):
                    return False
                await db.execute(
                    update(Match)
                    .where(Match.id == match.id)
                    .values(participants_data=source["participants_data"])
                )
                if source["pick_ban_data"]:
                    await DraftPersistenceService(db)._update_pick_ban_data(
                        match.id, source["pick_ban_data"]
                    )

        queued = await db.scalar(
            select(QueuePlayer)
            .where(func.lower(QueuePlayer.summoner_name) == func.lower(clean_name(summoner_name)))
            .with_for_update()
        )
        if queued and queued.custom_session_id and queued.custom_session_id != session_id:
            if not same_installation(queued.custom_session_id, session_id):
                return False
            queued.custom_session_id = session_id
        await db.commit()

    await state_manager.rebind_acceptance_session(summoner_name, session_id)
    return True
