"""
Matchmaking Orchestrator Task

Task que monitora a fila e cria partidas automaticamente.
"""

import logging
from functools import partial
from typing import Optional

from app.infrastructure.cache.concurrency import DistributedLock
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external.discord_setup import discord_is_configured
from app.infrastructure.repositories.discord_lol_link_repository_impl import (
    SQLAlchemyDiscordLolLinkRepository,
)
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)
from app.infrastructure.repositories.player_repository_impl import (
    SQLAlchemyPlayerRepository,
)
from app.infrastructure.repositories.match_repository_impl import (
    SQLAlchemyMatchRepository,
)
from app.application.services.queue_service import QueueService, publish_queue_update
from app.application.services.matchmaking_service import (
    MatchmakingResult,
    MatchmakingService,
    TeamAssignment,
)
from app.domain.entities.match import Match
from app.domain.entities.queue_player import QueuePlayer
from app.domain.exceptions import ValidationError
from app.domain.names import normalize_identity
from app.application.services.match_acceptance_service import (
    get_match_acceptance_service,
)
from app.infrastructure.tasks.base import BackgroundTask

logger = logging.getLogger(__name__)


class MatchmakingOrchestratorTask(BackgroundTask):
    """
    Orquestrador de matchmaking automático.
    
    Responsabilidades:
    1. Verifica fila a cada 5 segundos
    2. Se >= 10 jogadores, cria partida
    3. Remove jogadores da fila
    4. Inicia processo de aceitação
    5. Broadcast via WebSocket
    """
    
    DEFAULT_INTERVAL = 5.0  # 5 segundos (igual Spring)
    PLAYERS_NEEDED = 10
    
    def __init__(self, interval_seconds: float = DEFAULT_INTERVAL):
        super().__init__(
            name="matchmaking_orchestrator",
            interval_seconds=interval_seconds,
        )
        self._creating_match = False  # Lock para evitar duplicação
    
    async def execute(self) -> None:
        """Verifica fila e cria match se necessário."""
        # Evita criar múltiplas matches simultaneamente
        if self._creating_match:
            logger.debug("[Matchmaking] Já criando match, pulando iteração")
            return
        
        from app.interfaces.discord import runtime

        try:
            self._creating_match = True
            
            # até o aceite existir, quem reabre o app espera: a sessão nova não se perde
            async with DistributedLock("formation").acquire():
                # a trava vale até o commit da partida: ninguém entra nem sai da fila no meio
                async with DistributedLock("queue").acquire(), AsyncSessionLocal() as session:
                    # 1. Verifica se há jogadores suficientes
                    queue_service = QueueService(
                        SQLAlchemyPlayerRepository(session),
                        SQLAlchemyQueuePlayerRepository(session),
                        SQLAlchemyDiscordLolLinkRepository(session),
                        partial(discord_is_configured, session),
                        runtime.in_queue_channel,
                    )

                    removed, away = await queue_service.sweep_presence()
                    if removed:
                        await session.commit()
                        state = await queue_service.get_queue_state()
                        names = {player.summoner_name for player in state.players}
                        names.update(gone["summonerName"] for gone in removed)
                        await publish_queue_update(state, sorted(names), removed)

                    ready_players = await queue_service.check_ready_for_match(away)
                
                    if not ready_players or len(ready_players) < self.PLAYERS_NEEDED:
                        # Não há jogadores suficientes
                        return
                
                    logger.info(
                        f"[Matchmaking] 🎮 {len(ready_players)} jogadores prontos! "
                        f"Criando partida..."
                    )
                
                    players = ready_players[:self.PLAYERS_NEEDED]
                    match = await self._create(session, queue_service, players)
                    if match is None:
                        return

                await self._start_acceptance(match, players)
            
        except Exception as e:
            logger.error(f"[Matchmaking] ❌ Erro ao criar match: {e}", exc_info=True)
            # Não propaga exceção para não parar a task
        finally:
            self._creating_match = False

    async def force(self, names: list[str]) -> Match:
        """
        Partida com os times e lanes do administrador (E335), pelo mesmo caminho da automática.

        `names`: azul e depois vermelho, cada um na ordem topo, selva, meio, atirador, suporte.
        Só entra quem está na fila: é a sessão da vaga que permite aceitar.
        """
        async with DistributedLock("formation").acquire():
            async with DistributedLock("queue").acquire(), AsyncSessionLocal() as session:
                queue_repo = SQLAlchemyQueuePlayerRepository(session)
                queued = {
                    normalize_identity(player.summoner_name): player
                    for player in await queue_repo.get_all_in_queue()
                }
                missing = [name for name in names if normalize_identity(name) not in queued]
                if missing:
                    raise ValidationError(f"Estes jogadores não estão na fila: {', '.join(missing)}")
                players = [queued[normalize_identity(name)] for name in names]
                if len({player.summoner_name for player in players}) != self.PLAYERS_NEEDED:
                    raise ValidationError("Jogadores duplicados não são permitidos")
                chosen = [player.summoner_name for player in players]
                match = await self._create(
                    session,
                    QueueService(SQLAlchemyPlayerRepository(session), queue_repo),
                    players,
                    MatchmakingResult(TeamAssignment(*chosen[:5]), TeamAssignment(*chosen[5:])),
                )
                if match is None:
                    raise ValidationError("A fila mudou; tente de novo")
            await self._start_acceptance(match, players)
        return match

    async def _create(
        self,
        session,
        queue_service: QueueService,
        players: list[QueuePlayer],
        teams: Optional[MatchmakingResult] = None,
    ) -> Optional[Match]:
        """Tira os dez da fila e grava a partida. Quem chama segura a trava da fila."""
        summoner_names = [player.summoner_name for player in players]
        removed_count = await queue_service.remove_players_for_match(summoner_names)
        if removed_count != len(summoner_names):
            # alguém saiu entre a leitura e a remoção: tenta no próximo ciclo
            await session.rollback()
            logger.warning(
                "[Matchmaking] Fila mudou (%s de %s); partida não criada",
                removed_count,
                len(summoner_names),
            )
            return None

        matchmaking_service = MatchmakingService(
            SQLAlchemyPlayerRepository(session),
            SQLAlchemyMatchRepository(session),
        )
        match = await matchmaking_service.create_match(
            summoner_names,
            queue_players=players,
            teams=teams,
        )
        await session.commit()  # antes de sair da sessão

        # quem ficou na fila precisa ver que os 10 saíram
        remaining = await queue_service.get_queue_state()
        await publish_queue_update(remaining, [p.summoner_name for p in remaining.players])
        return match

    async def _start_acceptance(self, match: Match, players: list[QueuePlayer]) -> None:
        """Inicia o aceite, fora da transação e da trava da fila."""
        logger.info(
            f"[Matchmaking] ✅ Match #{match.id} criada! "
            f"Blue: {match.team1_players[:5]} | "
            f"Red: {match.team2_players[:5]}"
        )
        await get_match_acceptance_service().create_acceptance(
            match_id=match.id,
            player_names=[player.summoner_name for player in players],
            player_session_ids={
                player.summoner_name: player.custom_session_id
                for player in players
                if player.custom_session_id
            },
        )
        logger.info(f"[Matchmaking] 🎯 Sessão de aceitação iniciada para match #{match.id}")
