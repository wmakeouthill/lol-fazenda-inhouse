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
from app.application.services.matchmaking_service import MatchmakingService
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
                
                    # 2. Extrai nomes dos jogadores (primeiros 10)
                    summoner_names = [
                        p.summoner_name 
                        for p in ready_players[:self.PLAYERS_NEEDED]
                    ]
                    player_session_ids = {
                        p.summoner_name: p.custom_session_id
                        for p in ready_players[:self.PLAYERS_NEEDED]
                        if p.custom_session_id
                    }
                
                    # 3. Remove da fila (IMPORTANTE!)
                    removed_count = await queue_service.remove_players_for_match(
                        summoner_names
                    )
                    if removed_count != len(summoner_names):
                        # alguém saiu entre a leitura e a remoção: tenta no próximo ciclo
                        await session.rollback()
                        logger.warning(
                            "[Matchmaking] Fila mudou (%s de %s); partida não criada",
                            removed_count,
                            len(summoner_names),
                        )
                        return
                
                    # 4. Cria a partida (balanceamento)
                    matchmaking_service = MatchmakingService(
                        SQLAlchemyPlayerRepository(session),
                        SQLAlchemyMatchRepository(session),
                    )
                
                    match = await matchmaking_service.create_match(
                        summoner_names,
                        queue_players=ready_players,
                    )
                
                    # Commit antes de sair da sessão
                    await session.commit()

                    # quem ficou na fila precisa ver que os 10 saíram
                    remaining = await queue_service.get_queue_state()
                    await publish_queue_update(remaining, [p.summoner_name for p in remaining.players])

                logger.info(
                    f"[Matchmaking] ✅ Match #{match.id} criada! "
                    f"Blue: {match.team1_players[:5]} | "
                    f"Red: {match.team2_players[:5]}"
                )
            
                # 5. Inicia processo de aceitação (fora da transação e da trava)
                acceptance_service = get_match_acceptance_service()
                await acceptance_service.create_acceptance(
                    match_id=match.id,
                    player_names=summoner_names,
                    player_session_ids=player_session_ids,
                )
            
                logger.info(
                    f"[Matchmaking] 🎯 Sessão de aceitação iniciada para match #{match.id}"
                )
            
        except Exception as e:
            logger.error(f"[Matchmaking] ❌ Erro ao criar match: {e}", exc_info=True)
            # Não propaga exceção para não parar a task
        finally:
            self._creating_match = False
